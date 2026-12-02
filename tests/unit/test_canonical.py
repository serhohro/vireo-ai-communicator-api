"""
RFC 8785 (JCS) conformance of ``core.crypto.canonical`` plus the Vireo NFC
profile, and hardening of the wire parser.

Expected values marked "RFC 8785" are taken from the RFC itself
(section 3.2.2.2 string example, 3.2.3 sorting example, Appendix B numbers).

Non-ASCII characters are written as named or 8-digit escapes on purpose:
literal combining marks would be silently NFC-normalized by some editors.
"""

import ast
import json
import struct
from pathlib import Path

import pytest

from core.crypto.blake2b import did_hash
from core.crypto.canonical import (
    HEADER_SIZE,
    MAX_DEPTH,
    canonical_wire_bytes,
    format_number,
    jcs_serialize,
    parse_wire_bytes,
)
from core.errors import CanonicalizationError, WireFormatError

EURO = "\N{EURO SIGN}"
ACUTE = "\N{COMBINING ACUTE ACCENT}"
E_ACUTE = "\N{LATIN SMALL LETTER E WITH ACUTE}"
O_UML = "\N{LATIN SMALL LETTER O WITH DIAERESIS}"
GRIN = "\N{GRINNING FACE}"                          # U+1F600, a surrogate pair in UTF-16
HALFWIDTH_STOP = "\N{HALFWIDTH IDEOGRAPHIC FULL STOP}"   # U+FF61, NFC-stable
PRIVATE_USE = "\U0000e000"
LINEAR_B = "\U00010000"
DALET_DAGESH = "\N{HEBREW LETTER DALET WITH DAGESH}"     # U+FB33, composition exclusion
LINE_SEP = "\N{LINE SEPARATOR}"
BS = "\\"


def j(obj) -> str:
    return jcs_serialize(obj).decode("utf-8")


# ----------------------------- Numbers -----------------------------

# RFC 8785 Appendix B: IEEE-754 bit pattern -> canonical text.
RFC8785_NUMBERS = [
    ("0000000000000000", "0"),
    ("8000000000000000", "0"),                       # -0
    ("0000000000000001", "5e-324"),
    ("8000000000000001", "-5e-324"),
    ("7fefffffffffffff", "1.7976931348623157e+308"),
    ("ffefffffffffffff", "-1.7976931348623157e+308"),
    ("4340000000000000", "9007199254740992"),
    ("c340000000000000", "-9007199254740992"),
    ("4430000000000000", "295147905179352830000"),
    ("44b52d02c7e14af5", "9.999999999999997e+22"),
    ("44b52d02c7e14af6", "1e+23"),
    ("44b52d02c7e14af7", "1.0000000000000001e+23"),
    ("444b1ae4d6e2ef4e", "999999999999999700000"),
    ("444b1ae4d6e2ef4f", "999999999999999900000"),
    ("444b1ae4d6e2ef50", "1e+21"),
    ("3eb0c6f7a0b5ed8c", "9.999999999999997e-7"),
    ("3eb0c6f7a0b5ed8d", "0.000001"),
    ("41b3de4355555553", "333333333.3333332"),
    ("41b3de4355555554", "333333333.33333325"),
    ("41b3de4355555555", "333333333.3333333"),
    ("41b3de4355555556", "333333333.3333334"),
    ("41b3de4355555557", "333333333.33333343"),
    ("becbf647612f3696", "-0.0000033333333333333333"),
    ("43143ff3c1cb0959", "1424953923781206.2"),
]


def _double(bits_hex: str) -> float:
    return struct.unpack(">d", bytes.fromhex(bits_hex))[0]


class TestNumbers:
    @pytest.mark.parametrize("bits,expected", RFC8785_NUMBERS)
    def test_rfc8785_appendix_b(self, bits, expected):
        assert format_number(_double(bits)) == expected
        assert j([_double(bits)]) == f"[{expected}]"

    @pytest.mark.parametrize("bits", ["7fffffffffffffff", "7ff0000000000000", "fff0000000000000"])
    def test_non_finite_rejected(self, bits):
        with pytest.raises(CanonicalizationError):
            j([_double(bits)])

    @pytest.mark.parametrize("value,expected", [
        (1.0, "1"),            # Python would write "1.0"
        (-0.0, "0"),
        (1.5, "1.5"),
        (0.1, "0.1"),
        (1e16, "10000000000000000"),   # Python repr: "1e+16"
        (1e-5, "0.00001"),             # Python repr: "1e-05"
        (1e-7, "1e-7"),                # Python repr: "1e-07"
        (1e21, "1e+21"),
        (123456789.125, "123456789.125"),
    ])
    def test_ecmascript_layout(self, value, expected):
        assert format_number(value) == expected

    @pytest.mark.parametrize("bits,expected", RFC8785_NUMBERS)
    def test_numbers_roundtrip_exactly(self, bits, expected):
        x = _double(bits)
        parsed = json.loads(j([x]))[0]      # Python may parse integral text as int
        assert float(parsed) == x
        assert j([parsed]) == f"[{expected}]"   # re-canonicalizing is a fixed point

    @pytest.mark.parametrize("value,expected", [
        (0, "0"), (-1, "-1"), (2**53 - 1, "9007199254740991"),
        (2**53, "9007199254740992"),                    # exact double
        (1152921504606847000, "1152921504606847000"),   # canonical text of 2**60
        (10**21, "1e+21"),
    ])
    def test_integers(self, value, expected):
        assert j([value]) == f"[{expected}]"

    @pytest.mark.parametrize("value", [2**53 + 1, 2**60, -(2**53) - 1, 10**400])
    def test_integers_that_would_be_rounded_are_rejected(self, value):
        with pytest.raises(CanonicalizationError, match="string"):
            j([value])

    def test_bool_is_not_a_number(self):
        assert j([True, False, None]) == "[true,false,null]"


# ----------------------------- Strings -----------------------------

class TestStrings:
    def test_rfc8785_string_escaping(self):
        # RFC 8785 section 3.2.2.2 example. Input characters:
        #   EURO $ U+000F LF A ' B " \ \ " /
        # Expected JSON text:
        #   "EURO$<BS>u000f<BS>nA'B<BS>"<BS><BS><BS><BS><BS>"/"
        value = EURO + "$\x0f\nA'B" + '"' + BS + BS + '"/'
        expected = '"' + EURO + "$" + BS + "u000f" + BS + "nA'B" + BS + '"' + BS * 4 + BS + '"/"'
        assert j([value]) == f"[{expected}]"

    @pytest.mark.parametrize("ch,escaped", [
        ("\b", BS + "b"), ("\t", BS + "t"), ("\n", BS + "n"), ("\f", BS + "f"), ("\r", BS + "r"),
        ("\x00", BS + "u0000"), ("\x1f", BS + "u001f"),
        ("\x7f", "\x7f"),              # DEL is not escaped
        (LINE_SEP, LINE_SEP),          # nor is U+2028
        (E_ACUTE, E_ACUTE),
        (GRIN, GRIN),
    ])
    def test_minimal_escaping(self, ch, escaped):
        assert j([ch]) == f'["{escaped}"]'

    def test_lone_surrogate_rejected(self):
        with pytest.raises(CanonicalizationError):
            j([chr(0xD800)])


# ----------------------------- Object member order -----------------------------

class TestOrdering:
    def test_rfc8785_sorting_example(self):
        # RFC 8785 section 3.2.3, with U+FB33 swapped for NFC-stable U+FF61:
        # both sit above the surrogate range, which is where UTF-16 order decides.
        obj = {
            EURO: "Euro Sign",
            "\r": "Carriage Return",
            HALFWIDTH_STOP: "Halfwidth Ideographic Full Stop",
            "1": "One",
            GRIN: "Emoji: Grinning Face",
            "\x80": "Control",
            O_UML: "Latin Small Letter O With Diaeresis",
        }
        keys = list(json.loads(j(obj)))
        assert keys == ["\r", "1", "\x80", O_UML, EURO, GRIN, HALFWIDTH_STOP]

    def test_utf16_differs_from_code_point_order(self):
        # Code point order puts U+E000 first; UTF-16 puts the surrogate pair first.
        obj = {PRIVATE_USE: 1, LINEAR_B: 2}
        assert sorted(obj) == [PRIVATE_USE, LINEAR_B]
        assert list(json.loads(j(obj))) == [LINEAR_B, PRIVATE_USE]

    def test_nested_objects_sorted(self):
        assert j({"b": {"z": 1, "a": 2}, "a": [{"y": 1, "x": 2}]}) == \
            '{"a":[{"x":2,"y":1}],"b":{"a":2,"z":1}}'

    def test_non_str_keys_rejected(self):
        with pytest.raises(TypeError):
            j({1: "x"})


# ----------------------------- Vireo NFC profile -----------------------------

class TestNFCProfile:
    def test_values_and_keys_normalized(self):
        decomposed = "cafe" + ACUTE
        composed = "caf" + E_ACUTE
        assert j({decomposed: decomposed}) == '{"%s":"%s"}' % (composed, composed)

    def test_composition_exclusion(self):
        # NFC decomposes U+FB33 into DALET + DAGESH and does not recompose it.
        expected = "\N{HEBREW LETTER DALET}\N{HEBREW POINT DAGESH OR MAPIQ}"
        assert j([DALET_DAGESH]) == '["%s"]' % expected

    def test_keys_colliding_after_nfc_rejected(self):
        with pytest.raises(CanonicalizationError, match="duplicate"):
            j({E_ACUTE: 1, "e" + ACUTE: 2})

    def test_idempotent(self):
        once = jcs_serialize({"k" + ACUTE: ["e" + ACUTE, 1.0, {GRIN: None}]})
        assert jcs_serialize(json.loads(once)) == once


# ----------------------------- Structure / types -----------------------------

class TestStructure:
    def test_depth_limit(self):
        deep = cur = {}
        for _ in range(MAX_DEPTH + 1):
            cur["a"] = {}
            cur = cur["a"]
        with pytest.raises(CanonicalizationError, match="deeper"):
            j(deep)

    @pytest.mark.parametrize("value", [b"bytes", {1, 2}, object()])
    def test_unsupported_types(self, value):
        with pytest.raises(TypeError):
            j([value])

    def test_tuple_is_array(self):
        assert j({"t": (1, 2)}) == '{"t":[1,2]}'


# ----------------------------- Wire encoding / parsing -----------------------------

def _env(**overrides):
    env = {
        "intent": "PROPOSE",
        "timestamp_ms": 1773168000000,
        "nonce": bytes(16),
        "sender_did_hash": did_hash("did:vireo:alice"),
        "recipient_did_hash": did_hash("did:vireo:bob"),
        "payload": {EURO: 1.5, GRIN: [1e21, -0.0], "a": "cafe" + ACUTE},
    }
    env.update(overrides)
    return env


def _with_payload(raw: bytes) -> bytes:
    wire = canonical_wire_bytes(_env(payload={}))
    return wire[:HEADER_SIZE] + struct.pack(">I", len(raw)) + raw


class TestWireEncoding:
    @pytest.mark.parametrize("ts", [-1, 2**64, True, 1.5, "1"])
    def test_bad_timestamp(self, ts):
        with pytest.raises(ValueError, match="timestamp_ms"):
            canonical_wire_bytes(_env(timestamp_ms=ts))

    def test_max_timestamp(self):
        wire = canonical_wire_bytes(_env(timestamp_ms=2**64 - 1))
        assert parse_wire_bytes(wire)["timestamp_ms"] == 2**64 - 1

    def test_hashes_must_be_bytes(self):
        with pytest.raises(ValueError, match="DID hashes"):
            canonical_wire_bytes(_env(sender_did_hash="x" * 32))

    def test_memoryview_accepted(self):
        env = _env(nonce=memoryview(bytes(16)))
        assert canonical_wire_bytes(env) == canonical_wire_bytes(_env())

    @pytest.mark.parametrize("payload", [[1, 2], "x", None])
    def test_payload_must_be_object(self, payload):
        with pytest.raises(TypeError):
            canonical_wire_bytes(_env(payload=payload))

    def test_payload_with_floats_and_non_bmp_keys_roundtrips(self):
        wire = canonical_wire_bytes(_env())
        payload = parse_wire_bytes(wire)["payload"]
        assert list(payload) == ["a", EURO, GRIN]
        assert payload == {"a": "caf" + E_ACUTE, EURO: 1.5, GRIN: [1e21, 0]}
        assert canonical_wire_bytes(_env(payload=payload)) == wire


class TestWireParsing:
    def test_trailing_bytes_rejected(self):
        wire = canonical_wire_bytes(_env())
        with pytest.raises(WireFormatError, match="trailing"):
            parse_wire_bytes(wire + b"\x00")

    def test_truncated(self):
        wire = canonical_wire_bytes(_env())
        with pytest.raises(WireFormatError, match="Truncated"):
            parse_wire_bytes(wire[:-1])

    def test_oversized_length_field(self):
        wire = canonical_wire_bytes(_env(payload={}))
        bad = wire[:HEADER_SIZE] + struct.pack(">I", 2**32 - 1) + b"{}"
        with pytest.raises(WireFormatError, match="exceeds"):
            parse_wire_bytes(bad)

    def test_bad_version(self):
        wire = bytearray(canonical_wire_bytes(_env()))
        wire[4:6] = b"\x03\x00"
        with pytest.raises(WireFormatError, match="version"):
            parse_wire_bytes(bytes(wire))

    def test_unknown_intent_id(self):
        wire = bytearray(canonical_wire_bytes(_env()))
        wire[6:8] = b"\x00\x63"
        with pytest.raises(WireFormatError, match="intent"):
            parse_wire_bytes(bytes(wire))

    @pytest.mark.parametrize("raw,match", [
        (b'{"a":1,"a":2}', "duplicate"),
        (b'{"a":NaN}', "non-finite"),
        (b'{"a":Infinity}', "non-finite"),
        (b'[1,2]', "object"),
        (b'{"a":', "JSON"),
        (b'{"a":"\xff"}', "UTF-8"),
    ])
    def test_bad_payloads(self, raw, match):
        with pytest.raises(WireFormatError, match=match):
            parse_wire_bytes(_with_payload(raw))

    def test_hostile_nesting_rejected_without_crashing(self):
        raw = (b'{"a":' * 100_000) + b"1" + (b"}" * 100_000)
        with pytest.raises(WireFormatError, match="deep"):
            parse_wire_bytes(_with_payload(raw))

    def test_over_depth_payload_cannot_be_recanonicalized(self):
        # Parsing stays cheap (no Python-level depth walk); the MAX_DEPTH limit
        # is enforced when the envelope is re-canonicalized for verification.
        depth = MAX_DEPTH + 2
        raw = (b'{"a":' * depth) + b"1" + (b"}" * depth)
        env = parse_wire_bytes(_with_payload(raw))
        with pytest.raises(CanonicalizationError, match="deeper"):
            canonical_wire_bytes(env)

    def test_errors_are_value_errors(self):
        # Callers that catch ValueError (e.g. the HTTP layer) keep working.
        assert issubclass(WireFormatError, ValueError)
        assert issubclass(CanonicalizationError, ValueError)

    def test_bytearray_input(self):
        wire = canonical_wire_bytes(_env())
        env = parse_wire_bytes(bytearray(wire))
        assert isinstance(env["nonce"], bytes)


def test_no_assert_statements_in_core():
    """``assert`` vanishes under ``python -O``; production checks must not rely on it."""
    core = Path(__file__).resolve().parents[2] / "core"
    offenders = [
        f"{path.relative_to(core.parent)}:{node.lineno}"
        for path in core.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Assert)
    ]
    assert not offenders, offenders
