"""
Property-based fuzzing of the core wire format, signatures and state machine.

Requires ``hypothesis`` (skipped otherwise). Increase effort with
``VIREO_FUZZ_PROFILE=thorough pytest tests/fuzz``.
"""

import json
import os

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings, strategies as st  # noqa: E402

from core.crypto.canonical import (  # noqa: E402
    HEADER_SIZE,
    INTENT,
    canonical_wire_bytes,
    jcs_serialize,
    parse_wire_bytes,
)
from core.crypto.ed25519 import sign_vireo_message, verify_vireo_message  # noqa: E402
from core.protocol.state import ProtocolState, VireoStateMachine  # noqa: E402
from core.errors import CanonicalizationError, IllegalTransitionError  # noqa: E402

settings.register_profile("vireo", max_examples=200, deadline=None,
                          suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("thorough", max_examples=5000, deadline=None,
                          suppress_health_check=[HealthCheck.too_slow])
settings.load_profile(os.getenv("VIREO_FUZZ_PROFILE", "vireo"))

SK = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
PK = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"

SAFE = 2**53 - 1
# Text biased towards the cases canonicalization must get right: non-BMP
# characters (UTF-16 key order), the U+E000–U+FFFF range that sorts
# differently in UTF-16 vs code points, and non-NFC sequences.
tricky_text = st.text(
    alphabet=st.one_of(
        st.characters(blacklist_categories=("Cs",)),
        st.sampled_from(["\ue000", "\uffff", "😀", "𐀀",
                         "e", "\u0301", "é", "\ufa2a"]),
    ),
    max_size=8,
)
json_scalars = (st.none() | st.booleans() | st.integers(-SAFE, SAFE)
                | st.floats(allow_nan=False, allow_infinity=False) | tricky_text)
json_values = st.recursive(
    json_scalars,
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(tricky_text, inner, max_size=4),
    max_leaves=12,
)


def _canonicalizable(payload):
    """Drop inputs that are legitimately rejected (keys colliding after NFC)."""
    try:
        jcs_serialize(payload)
        return True
    except CanonicalizationError:
        return False
envelopes = st.fixed_dictionaries({
    "intent": st.sampled_from(sorted(INTENT)),
    "timestamp_ms": st.integers(0, 2**64 - 1),
    "nonce": st.binary(min_size=16, max_size=16),
    "sender_did_hash": st.binary(min_size=32, max_size=32),
    "recipient_did_hash": st.binary(min_size=32, max_size=32),
    "payload": st.dictionaries(tricky_text, json_values, max_size=5).filter(_canonicalizable),
})


@given(st.binary(max_size=512))
def test_parser_only_raises_value_error(data):
    try:
        env = parse_wire_bytes(data)
    except ValueError:
        return
    assert isinstance(env, dict)


@given(st.binary(min_size=HEADER_SIZE + 4, max_size=HEADER_SIZE + 64))
def test_parser_with_valid_magic(data):
    data = b"VIRE\x03\x01" + data[6:]
    try:
        parse_wire_bytes(data)
    except ValueError:
        pass


@given(envelopes)
def test_roundtrip(env):
    wire = canonical_wire_bytes(env)
    parsed = parse_wire_bytes(wire)
    # Header survives exactly; payload strings come back NFC-normalized.
    assert {k: v for k, v in parsed.items() if k != "payload"} == \
           {k: v for k, v in env.items() if k != "payload"}
    assert parsed["payload"] == json.loads(jcs_serialize(env["payload"]))
    # Canonical form is a fixed point.
    assert canonical_wire_bytes(parsed) == wire


@given(envelopes, st.data())
def test_any_bit_flip_breaks_signature(env, data):
    wire = canonical_wire_bytes(env)
    sig = sign_vireo_message(SK, wire)
    i = data.draw(st.integers(0, len(wire) - 1))
    bit = data.draw(st.integers(0, 7))
    tampered = bytearray(wire)
    tampered[i] ^= 1 << bit
    ok, _ = verify_vireo_message(PK, bytes(tampered), sig)
    assert not ok


@given(st.lists(st.sampled_from(list(ProtocolState)), max_size=30))
def test_state_machine_never_takes_illegal_edge(targets):
    sm = VireoStateMachine()
    for target in targets:
        before = sm.state
        allowed = target in VireoStateMachine.VALID_TRANSITIONS[before]
        try:
            sm.transition(target)
        except IllegalTransitionError:
            assert not allowed
            assert sm.state == before
        else:
            assert allowed
    for a, b in zip(sm.history, sm.history[1:]):
        assert b in VireoStateMachine.VALID_TRANSITIONS[a]


# ----------------------------- differential: optimized vs reference -----------------------------

from tests.fuzz.jcs_reference import reference_jcs_serialize  # noqa: E402

any_payload = st.recursive(
    json_scalars | st.integers() | st.floats(),          # incl. big ints, NaN, inf
    lambda inner: st.lists(inner, max_size=4)
    | st.tuples(inner, inner)
    | st.dictionaries(tricky_text, inner, max_size=4),
    max_leaves=16,
)


def _outcome(fn, value):
    try:
        return ("ok", fn(value))
    except (TypeError, CanonicalizationError) as e:
        return ("error", type(e).__name__)


@given(st.dictionaries(tricky_text, any_payload, max_size=6) | st.lists(any_payload, max_size=6))
def test_optimized_serializer_matches_reference(value):
    assert _outcome(jcs_serialize, value) == _outcome(reference_jcs_serialize, value)
