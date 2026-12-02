"""
RFC 8785 JSON Canonicalization Scheme (JCS) + Vireo wire encoding.

Wire layout:
┌──────────────────────────────────────────────┐
│ Header (96 bytes)                            │
│  Magic           4B   b"VIRE"                │
│  Version         2B   uint16 BE = 0x0301     │
│  Intent          2B   uint16 BE              │
│  Timestamp       8B   uint64 BE (ms)         │
│  Nonce          16B   random bytes           │
│  Sender hash    32B   BLAKE2b-256            │
│  Recipient hash 32B   BLAKE2b-256            │
├──────────────────────────────────────────────┤
│ Payload Length   4B   uint32 BE              │
│ Payload          var  RFC 8785 JCS JSON      │
└──────────────────────────────────────────────┘

Payload canonicalization (specification/WIRE_FORMAT_v3.1.md, "Canonical Rules"):

* RFC 8785 serialization: no insignificant whitespace, minimal string
  escaping, numbers in ECMAScript ``Number.prototype.toString`` form,
  object members sorted by their names as **UTF-16 code units**
  (RFC 8785 §3.2.3).
* Vireo profile on top of RFC 8785: every string (keys and values) is
  NFC-normalized first. Two keys that become equal after NFC are rejected as
  duplicates rather than silently merged.
* Numbers are IEEE-754 doubles (RFC 8785 §3.2.2.3). Integers beyond the
  I-JSON safe range ±(2**53 − 1) are accepted only when their canonical
  double text is exactly the same integer; anything that would be silently
  rounded is rejected. NaN/±Infinity are rejected.
"""

import json
import math
import struct
import unicodedata
from json.encoder import encode_basestring as _json_string
from typing import Any

from core.config import config
from core.errors import CanonicalizationError, WireFormatError
from core.version import WIRE_VERSION

WIRE_MAGIC = b"VIRE"
HEADER_SIZE = 4 + 2 + 2 + 8 + 16 + 32 + 32   # 96 bytes
LENGTH_SIZE = 4

INTENT = {
    "DISCOVER":  1,
    "PROPOSE":   2,
    "NEGOTIATE": 3,
    "COMMIT":    4,
    "REJECT":    5,
    "EXECUTE":   6,
    "VERIFY":    7,
    "DONE":      8,
    "ESCALATED": 9,
    "CANCELLED": 10,
    "FAILED":    11,
    "TIMEOUT":   12,
}
REVERSE_INTENT = {v: k for k, v in INTENT.items()}

MAX_SAFE_INTEGER = 2**53 - 1      # I-JSON (RFC 7493 §2.2)
MAX_DEPTH = 128                   # nesting limit enforced when canonicalizing
_UINT64_MAX = 2**64 - 1
_BYTES_LIKE = (bytes, bytearray, memoryview)


# ───────────────────────── RFC 8785 serialization ─────────────────────────
#
# Hot path. The reference implementation (tests/fuzz/jcs_reference.py) is the
# readable spec; this version is differential-fuzzed against it. Tricks used:
#   * dispatch on exact ``type(v)`` (cheap identity checks) before isinstance;
#   * scalars are emitted inline inside the dict/list loops (no recursion);
#   * ASCII keys need neither NFC nor a duplicate check (dict keys are unique
#     and ASCII is NFC-stable), and their UTF-16 order is plain str order;
#   * non-integral floats in [1e-4, 1e16) print identically in Python and
#     ECMAScript, so ``float.__repr__`` is used directly there.

_S = MAX_SAFE_INTEGER
_INF = math.inf
_is_nfc = unicodedata.is_normalized
_normalize = unicodedata.normalize


def _nfc(s: str) -> str:
    if s.isascii() or _is_nfc("NFC", s):
        return s
    return _normalize("NFC", s)


def _utf16_key(item):
    return item[0].encode("utf-16-be")


def format_number(value: float) -> str:
    """ECMAScript ``Number.prototype.toString`` for a finite double (RFC 8785 section 3.2.2.3)."""
    if value.is_integer():                          # finite and integral (never NaN/inf)
        if -_S <= value <= _S:
            return "0" if value == 0 else str(int(value))   # -0.0 -> "0"
    elif value != value or value == _INF or value == -_INF:
        raise CanonicalizationError(f"JCS forbids non-finite numbers: {value!r}")
    else:
        r = float.__repr__(value)
        if "e" not in r:                            # Python fixed notation == ECMAScript here
            return r
    # General case: re-lay-out repr()'s shortest round-trip digits per ECMAScript.
    sign = "-" if value < 0 else ""
    mantissa, _, exp = float.__repr__(abs(value)).partition("e")
    int_part, _, frac_part = mantissa.partition(".")
    digits = int_part + frac_part
    point = len(int_part) + (int(exp) if exp else 0)
    stripped = digits.lstrip("0")
    point -= len(digits) - len(stripped)
    digits = stripped.rstrip("0")
    k, n = len(digits), point                       # value = 0.digits * 10**n
    if k <= n <= 21:
        out = digits + "0" * (n - k)
    elif 0 < n <= 21:
        out = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * -n + digits
    else:
        e = n - 1
        out = digits[0] + ("." + digits[1:] if k > 1 else "") + ("e+" if e >= 0 else "e-") + str(abs(e))
    return sign + out


def _format_big_int(value: int) -> str:
    """
    RFC 8785 treats every number as an IEEE-754 double. An integer beyond
    +/-(2**53-1) is accepted only if its double's canonical text denotes exactly
    the same integer (e.g. 2**53, or 1152921504606847000) -- i.e. exactly what
    a JavaScript implementation would emit, with no silent rounding.
    """
    from decimal import Decimal     # rare path; keeps module import cheap

    try:
        text = format_number(float(value))
    except OverflowError:
        text = None
    if text is None or Decimal(text) != value:
        raise CanonicalizationError(
            f"integer {value} is not exactly representable as a canonical IEEE-754 "
            f"double; encode it as a string"
        )
    return text


def _scalar(v) -> str:
    """Canonical text of a non-container value whose exact type was not matched inline."""
    if isinstance(v, str):                          # str subclasses, e.g. str-valued Enums
        return _json_string(_nfc(v))
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return int.__repr__(v) if -_S <= v <= _S else _format_big_int(v)
    if isinstance(v, float):
        return format_number(v)
    raise TypeError(f"JCS cannot serialize {type(v).__name__}")


def _emit_value(v, out, depth, append):
    t = type(v)
    if t is str:
        append(_json_string(v) if v.isascii() else _json_string(_nfc(v)))
    elif t is int:
        append(int.__repr__(v) if -_S <= v <= _S else _format_big_int(v))
    elif t is float:
        append(format_number(v))
    elif t is bool:
        append("true" if v else "false")
    elif v is None:
        append("null")
    elif t is dict or t is list or t is tuple or isinstance(v, (dict, list, tuple)):
        _serialize(v, out, depth + 1)
    else:
        append(_scalar(v))


def _serialize(value: Any, out: list, depth: int) -> None:
    """Emit a container (dict/list/tuple or subclass) or delegate a scalar.

    Each member is emitted with a single ``append`` (separator + key + value
    for scalars); this halves the interpreter work on large payloads.
    """
    if depth > MAX_DEPTH:
        raise CanonicalizationError(f"payload nested deeper than {MAX_DEPTH}")
    append = out.append

    if isinstance(value, dict):
        try:
            # One C-level pass: str.join rejects non-str keys, isascii checks the rest.
            ascii_keys = "".join(value).isascii()
        except TypeError:
            ascii_keys = False                      # non-str key: reported below
        if ascii_keys:
            keys = sorted(value)
            pairs = None
        else:
            pairs = []
            seen = set()
            for k, v in value.items():
                if not isinstance(k, str):
                    raise TypeError(f"JCS object keys must be str, got {type(k).__name__}")
                nk = _nfc(k)
                if nk in seen:
                    raise CanonicalizationError(f"duplicate key after NFC normalization: {nk!r}")
                seen.add(nk)
                pairs.append((nk, v))
            pairs.sort(key=_utf16_key)
            keys = [k for k, _ in pairs]
        sep = "{"
        for i, k in enumerate(keys):
            v = value[k] if pairs is None else pairs[i][1]
            prefix = sep + _json_string(k) + ":"
            sep = ","
            t = type(v)
            # Inline the common scalars; everything else goes through _emit_value.
            if t is str:
                append(prefix + (_json_string(v) if v.isascii() else _json_string(_nfc(v))))
            elif t is int:
                append(prefix + (int.__repr__(v) if -_S <= v <= _S else _format_big_int(v)))
            elif t is float:
                append(prefix + format_number(v))
            elif t is bool:
                append(prefix + ("true" if v else "false"))
            elif v is None:
                append(prefix + "null")
            else:
                append(prefix)
                _emit_value(v, out, depth, append)
        append("{}" if sep == "{" else "}")

    elif isinstance(value, (list, tuple)):
        if value and type(value[0]) is str:
            try:
                all_ascii = "".join(value).isascii()   # TypeError if any item is not str
            except TypeError:
                all_ascii = False
            if all_ascii:
                append("[" + ",".join(map(_json_string, value)) + "]")
                return
        sep = "["
        for v in value:
            t = type(v)
            if t is str:
                append(sep + (_json_string(v) if v.isascii() else _json_string(_nfc(v))))
            elif t is int:
                append(sep + (int.__repr__(v) if -_S <= v <= _S else _format_big_int(v)))
            elif t is float:
                append(sep + format_number(v))
            elif t is bool:
                append(sep + ("true" if v else "false"))
            elif v is None:
                append(sep + "null")
            else:
                append(sep)
                _emit_value(v, out, depth, append)
            sep = ","
        append("[]" if sep == "[" else "]")

    elif value is None:
        append("null")
    else:
        append(_scalar(value))


def jcs_serialize(obj: Any) -> bytes:
    """
    Canonical UTF-8 bytes of a JSON object or array (RFC 8785 + Vireo NFC profile).

    Raises:
        TypeError: unsupported type (e.g. bytes, non-str keys, scalar top level).
        CanonicalizationError (a ValueError): NaN/Infinity, inexact big integer,
            duplicate key after NFC, excessive nesting, lone surrogate.
    """
    if not isinstance(obj, (dict, list, tuple)):
        raise TypeError("JCS top level must be object or array")
    out: list[str] = []
    _serialize(obj, out, 0)
    try:
        return "".join(out).encode("utf-8")
    except UnicodeEncodeError as e:
        raise CanonicalizationError(f"string is not valid Unicode (lone surrogate?): {e}") from None


# ───────────────────────── Wire encoding ─────────────────────────

# Header (96 B) + payload length (4 B) as one precompiled struct.
_FRAME = struct.Struct(">4sHHQ16s32s32sI")
if _FRAME.size != HEADER_SIZE + LENGTH_SIZE:          # explicit check: survives `python -O`
    raise ImportError(f"wire frame is {_FRAME.size} bytes, expected {HEADER_SIZE + LENGTH_SIZE}")

_REQUIRED = ("intent", "timestamp_ms", "nonce", "sender_did_hash", "recipient_did_hash", "payload")


def canonical_wire_bytes(envelope: dict) -> bytes:
    """
    Build the canonical Vireo wire bytes.

    Required envelope keys:
        intent: str (one of INTENT)
        timestamp_ms: int, 0 <= t < 2**64
        nonce: bytes (16)
        sender_did_hash: bytes (32)
        recipient_did_hash: bytes (32)
        payload: dict
    """
    try:
        intent_str, ts, nonce, s_hash, r_hash, payload = (envelope[f] for f in _REQUIRED)
    except KeyError as e:
        raise ValueError(f"Missing envelope field: {e.args[0]}") from None

    intent_id = INTENT.get(intent_str) if isinstance(intent_str, str) else None
    if intent_id is None:
        raise ValueError(f"Unknown intent: {intent_str}")

    if type(ts) is not int and (not isinstance(ts, int) or isinstance(ts, bool)):
        raise ValueError("timestamp_ms must be an int in [0, 2**64)")
    if not 0 <= ts <= _UINT64_MAX:
        raise ValueError("timestamp_ms must be an int in [0, 2**64)")

    if not isinstance(nonce, _BYTES_LIKE) or len(nonce) != 16:
        raise ValueError("nonce must be 16 bytes")
    if not (isinstance(s_hash, _BYTES_LIKE) and isinstance(r_hash, _BYTES_LIKE)
            and len(s_hash) == 32 and len(r_hash) == 32):
        raise ValueError("DID hashes must be 32 bytes")

    if not isinstance(payload, dict):
        raise TypeError("payload must be a JSON object (dict)")
    payload_bytes = jcs_serialize(payload)
    if len(payload_bytes) > config.MAX_PAYLOAD_SIZE:
        raise ValueError(f"payload exceeds {config.MAX_PAYLOAD_SIZE} bytes")

    return _FRAME.pack(
        WIRE_MAGIC, WIRE_VERSION, intent_id, ts,
        bytes(nonce), bytes(s_hash), bytes(r_hash), len(payload_bytes),
    ) + payload_bytes


# ───────────────────────── Wire parsing ─────────────────────────

def _reject_duplicates(pairs):
    obj = dict(pairs)                     # C speed; duplicates collapse...
    if len(obj) != len(pairs):            # ...so a size mismatch reveals them
        seen = set()
        for k, _ in pairs:
            if k in seen:
                raise WireFormatError(f"duplicate key in payload: {k!r}")
            seen.add(k)
    return obj


def _reject_constant(name):
    raise WireFormatError(f"non-finite number in payload: {name}")


def parse_wire_bytes(data: bytes) -> dict:
    """
    Parse canonical wire bytes into an envelope dict. Does NOT verify the signature.

    Raises:
        WireFormatError (a ValueError): bad magic/version/intent, truncated or
            oversized payload, trailing bytes, invalid UTF-8/JSON, duplicate
            keys, NaN/Infinity, non-object payload, nesting beyond the JSON
            decoder's recursion limit. (Payloads deeper than MAX_DEPTH but within
            that limit parse, and are then rejected when re-canonicalized.)
    """
    if type(data) is not bytes:
        data = bytes(data)
    if len(data) < HEADER_SIZE + LENGTH_SIZE:
        raise WireFormatError(f"Wire message too short: {len(data)} bytes")

    magic, version, intent_id, timestamp_ms, nonce, s_hash, r_hash, payload_len = \
        _FRAME.unpack_from(data)
    if magic != WIRE_MAGIC:
        raise WireFormatError(f"Bad magic: {magic!r}")
    if version != WIRE_VERSION:
        raise WireFormatError(f"Unsupported version: {version:#06x}")
    intent = REVERSE_INTENT.get(intent_id)
    if intent is None:
        raise WireFormatError(f"Unknown intent id: {intent_id}")

    if payload_len > config.MAX_PAYLOAD_SIZE:
        raise WireFormatError(f"Payload length {payload_len} exceeds {config.MAX_PAYLOAD_SIZE}")
    start = HEADER_SIZE + LENGTH_SIZE
    end = start + payload_len
    if len(data) < end:
        raise WireFormatError("Truncated payload")
    if len(data) > end:
        raise WireFormatError(f"{len(data) - end} trailing bytes after payload")

    try:
        payload = json.loads(
            data[start:end].decode("utf-8"),
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except WireFormatError:
        raise
    except RecursionError:
        raise WireFormatError("payload nested too deeply") from None
    except ValueError as e:                       # UnicodeDecodeError, JSONDecodeError
        raise WireFormatError(f"Payload is not valid UTF-8 JSON: {e}") from None
    if type(payload) is not dict:
        raise WireFormatError("Payload must be a JSON object")

    return {
        "intent": intent,
        "timestamp_ms": timestamp_ms,
        "nonce": nonce,
        "sender_did_hash": s_hash,
        "recipient_did_hash": r_hash,
        "payload": payload,
    }
