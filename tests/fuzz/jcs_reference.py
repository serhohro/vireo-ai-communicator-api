"""
Reference (unoptimized) RFC 8785 + NFC serializer, frozen from the first
correct implementation. ``tests/fuzz/test_fuzz_core.py`` checks that the
optimized ``core.crypto.canonical.jcs_serialize`` is byte-identical to it.
Do not "optimize" this file.
"""

import math
import unicodedata
from decimal import Decimal
from json.encoder import encode_basestring as _json_string
from typing import Any

from core.crypto.canonical import MAX_DEPTH, MAX_SAFE_INTEGER
from core.errors import CanonicalizationError


def _nfc(s: str) -> str:
    if s.isascii() or unicodedata.is_normalized("NFC", s):
        return s
    return unicodedata.normalize("NFC", s)


def _utf16_key(item):
    return item[0].encode("utf-16-be")


def format_number(value: float) -> str:
    """ECMAScript ``Number.prototype.toString`` for a finite double (RFC 8785 §3.2.2.3)."""
    if value != value or value in (math.inf, -math.inf):
        raise CanonicalizationError(f"JCS forbids non-finite numbers: {value!r}")
    if value == 0:
        return "0"                                  # also covers -0.0
    if value.is_integer() and abs(value) <= MAX_SAFE_INTEGER:
        return str(int(value))                      # exact, and already shortest
    sign = "-" if value < 0 else ""
    # repr() yields the shortest round-tripping digits; only the layout differs.
    mantissa, _, exp = repr(abs(value)).partition("e")
    int_part, _, frac_part = mantissa.partition(".")
    digits = int_part + frac_part
    point = len(int_part) + (int(exp) if exp else 0)
    stripped = digits.lstrip("0")
    point -= len(digits) - len(stripped)
    digits = stripped.rstrip("0")
    k, n = len(digits), point                       # value = 0.digits × 10**n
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
    ±(2**53-1) is accepted only if its double's canonical text denotes exactly
    the same integer (e.g. 2**53, or 1152921504606847000) — i.e. exactly what
    a JavaScript implementation would emit, with no silent rounding.
    """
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


def _serialize(value: Any, out: list, depth: int) -> None:
    if depth > MAX_DEPTH:
        raise CanonicalizationError(f"payload nested deeper than {MAX_DEPTH}")
    if isinstance(value, str):
        out.append(_json_string(_nfc(value)))
    elif value is None:
        out.append("null")
    elif value is True:
        out.append("true")
    elif value is False:
        out.append("false")
    elif isinstance(value, int):
        if -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER:
            out.append(int.__repr__(value))
        else:
            out.append(_format_big_int(value))
    elif isinstance(value, float):
        out.append(format_number(value))
    elif isinstance(value, dict):
        items = []
        seen = set()
        for k, v in value.items():
            if not isinstance(k, str):
                raise TypeError(f"JCS object keys must be str, got {type(k).__name__}")
            nk = _nfc(k)
            if nk in seen:
                raise CanonicalizationError(f"duplicate key after NFC normalization: {nk!r}")
            seen.add(nk)
            items.append((nk, v))
        if all(k.isascii() for k, _ in items):
            items.sort()                            # ASCII: code point order == UTF-16 order
        else:
            items.sort(key=_utf16_key)
        out.append("{")
        first = True
        for k, v in items:
            if not first:
                out.append(",")
            first = False
            out.append(_json_string(k))
            out.append(":")
            _serialize(v, out, depth + 1)
        out.append("}")
    elif isinstance(value, (list, tuple)):
        out.append("[")
        for i, v in enumerate(value):
            if i:
                out.append(",")
            _serialize(v, out, depth + 1)
        out.append("]")
    else:
        raise TypeError(f"JCS cannot serialize {type(value).__name__}")


def reference_jcs_serialize(obj: Any) -> bytes:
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
