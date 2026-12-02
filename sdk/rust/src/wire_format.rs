//! Vireo Wire Format v3.1
//!
//! 96-byte Big-Endian header + RFC 8785 JCS payload.
//!
//! Layout:
//! ```text
//! +----------------------------------------------+
//! | Header (96 bytes)                            |
//! |  Magic           4B   "VIRE"                 |
//! |  Version         2B   0x0301 (v3.1)          |
//! |  Intent          2B   uint16 enum            |
//! |  Timestamp       8B   uint64 ms              |
//! |  Nonce          16B   random                 |
//! |  Sender hash    32B   BLAKE2b-256            |
//! |  Recipient hash 32B   BLAKE2b-256            |
//! +----------------------------------------------+
//! | Payload Length   4B   uint32                 |
//! | Payload          var  RFC 8785 JCS JSON      |
//! +----------------------------------------------+
//! ```

use serde_json::{Number, Value};
use std::collections::HashSet;
use unicode_normalization::UnicodeNormalization;

pub const WIRE_MAGIC: [u8; 4] = *b"VIRE";
pub const WIRE_VERSION: u16 = 0x0301;
pub const HEADER_SIZE: usize = 96;

pub const INTENT: &[(&str, u16)] = &[
    ("DISCOVER",  1),
    ("PROPOSE",   2),
    ("NEGOTIATE", 3),
    ("COMMIT",    4),
    ("REJECT",    5),
    ("EXECUTE",   6),
    ("VERIFY",    7),
    ("DONE",      8),
    ("ESCALATED", 9),
    ("CANCELLED", 10),
    ("FAILED",    11),
    ("TIMEOUT",   12),
];

pub fn intent_to_id(intent: &str) -> Option<u16> {
    INTENT.iter().find(|(n, _)| *n == intent).map(|(_, i)| *i)
}

pub fn id_to_intent(id: u16) -> Option<&'static str> {
    INTENT.iter().find(|(_, i)| *i == id).map(|(n, _)| *n)
}

/// Vireo envelope for wire encoding.
#[derive(Debug, Clone)]
pub struct Envelope {
    pub intent: String,
    pub timestamp_ms: u64,
    pub nonce: [u8; 16],
    pub sender_did_hash: [u8; 32],
    pub recipient_did_hash: [u8; 32],
    pub payload: Value,
}

/// Build the canonical Vireo wire bytes.
pub fn canonical_wire_bytes(env: &Envelope) -> Result<Vec<u8>, WireError> {
    let intent_id = intent_to_id(&env.intent)
        .ok_or_else(|| WireError::UnknownIntent(env.intent.clone()))?;

    let mut out = Vec::with_capacity(HEADER_SIZE + 64);

    // ── Header (96 bytes) ─────────────────────────────
    out.extend_from_slice(&WIRE_MAGIC);                       // 4B
    out.extend_from_slice(&WIRE_VERSION.to_be_bytes());       // 2B
    out.extend_from_slice(&intent_id.to_be_bytes());          // 2B
    out.extend_from_slice(&env.timestamp_ms.to_be_bytes());   // 8B
    out.extend_from_slice(&env.nonce);                        // 16B
    out.extend_from_slice(&env.sender_did_hash);              // 32B
    out.extend_from_slice(&env.recipient_did_hash);           // 32B

    debug_assert_eq!(out.len(), HEADER_SIZE);

    // ── Payload section ───────────────────────────────
    let payload_bytes = jcs_serialize(&env.payload)?;
    out.extend_from_slice(&(payload_bytes.len() as u32).to_be_bytes());
    out.extend_from_slice(&payload_bytes);

    Ok(out)
}

/// RFC 8785 JSON Canonicalization Scheme + the Vireo NFC profile.
///
/// Byte-identical with the Python reference (core/crypto/canonical.py):
/// - every string (keys and values) is NFC-normalized; keys that collide after
///   NFC are an error;
/// - object members sorted by key as UTF-16 code units (RFC 8785 section 3.2.3);
/// - numbers formatted like ECMAScript `Number.prototype.toString`
///   (RFC 8785 section 3.2.2.3): `1.0` -> `1`, `-0.0` -> `0`, `1e21` -> `1e+21`;
/// - integers beyond +/-(2^53 - 1) only if their double's canonical text is the
///   same integer; NaN / Infinity rejected;
/// - minimal string escaping, no insignificant whitespace.
pub fn jcs_serialize(value: &Value) -> Result<Vec<u8>, WireError> {
    let mut out = String::new();
    write_value(value, &mut out, 0)?;
    Ok(out.into_bytes())
}

/// Nesting limit enforced when canonicalizing (same as the Python reference).
pub const MAX_DEPTH: usize = 128;
const MAX_SAFE_INTEGER: i64 = 9_007_199_254_740_991;

fn nfc(s: &str) -> String {
    s.nfc().collect()
}

fn write_value(value: &Value, out: &mut String, depth: usize) -> Result<(), WireError> {
    if depth > MAX_DEPTH {
        return Err(WireError::Serialization(format!(
            "payload nested deeper than {MAX_DEPTH}"
        )));
    }
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => out.push_str(&format_number(n)?),
        Value::String(s) => write_string(&nfc(s), out),
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_value(item, out, depth + 1)?;
            }
            out.push(']');
        }
        Value::Object(map) => {
            let mut seen: HashSet<String> = HashSet::with_capacity(map.len());
            let mut members: Vec<(String, &Value)> = Vec::with_capacity(map.len());
            for (k, v) in map {
                let key = nfc(k);
                if !seen.insert(key.clone()) {
                    return Err(WireError::Serialization(format!(
                        "duplicate key after NFC normalization: {key:?}"
                    )));
                }
                members.push((key, v));
            }
            members.sort_by(|a, b| a.0.encode_utf16().cmp(b.0.encode_utf16()));
            out.push('{');
            for (i, (k, v)) in members.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_string(k, out);
                out.push(':');
                write_value(v, out, depth + 1)?;
            }
            out.push('}');
        }
    }
    Ok(())
}

/// RFC 8785 section 3.2.2.2: escape only `"`, `\` and control characters.
fn write_string(s: &str, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\x08' => out.push_str("\\b"),
            '\t' => out.push_str("\\t"),
            '\n' => out.push_str("\\n"),
            '\x0C' => out.push_str("\\f"),
            '\r' => out.push_str("\\r"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

fn format_number(n: &Number) -> Result<String, WireError> {
    if let Some(i) = n.as_i64() {
        if i.unsigned_abs() <= MAX_SAFE_INTEGER as u64 {
            return Ok(i.to_string());
        }
        return format_big_integer(i as i128);
    }
    if let Some(u) = n.as_u64() {
        return format_big_integer(u as i128);
    }
    match n.as_f64() {
        Some(f) => format_f64(f),
        None => Err(WireError::Serialization("unrepresentable number".to_string())),
    }
}

/// Integers beyond +/-(2^53 - 1) are valid only when the canonical text of
/// their double denotes exactly the same integer (no silent rounding).
fn format_big_integer(i: i128) -> Result<String, WireError> {
    let text = format_f64(i as f64)?;
    if parse_integer_text(&text) == Some(i) {
        return Ok(text);
    }
    Err(WireError::Serialization(format!(
        "integer {i} is not exactly representable as a canonical IEEE-754 double; encode it as a string"
    )))
}

/// Integer value of canonical number text ("123", "-1e+21", "1.5e+22"), if integral.
fn parse_integer_text(text: &str) -> Option<i128> {
    let (negative, body) = match text.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, text),
    };
    let magnitude: i128 = match body.split_once('e') {
        None => body.parse::<i128>().ok()?,
        Some((mantissa, exp)) => {
            let exp: i32 = exp.trim_start_matches('+').parse().ok()?;
            let (int_part, frac_part) = mantissa.split_once('.').unwrap_or((mantissa, ""));
            let shift = exp - frac_part.len() as i32;
            if shift < 0 {
                return None;
            }
            let digits: i128 = format!("{int_part}{frac_part}").parse().ok()?;
            digits.checked_mul(10i128.checked_pow(shift as u32)?)?
        }
    };
    Some(if negative { -magnitude } else { magnitude })
}

/// ECMAScript `Number.prototype.toString` for a finite double.
pub fn format_f64(x: f64) -> Result<String, WireError> {
    if !x.is_finite() {
        return Err(WireError::Serialization(format!(
            "JCS forbids non-finite numbers: {x}"
        )));
    }
    if x == 0.0 {
        return Ok("0".to_string());
    }
    if x.fract() == 0.0 && x.abs() <= MAX_SAFE_INTEGER as f64 {
        return Ok(format!("{}", x as i64));
    }

    let mut buf = ryu::Buffer::new();
    let raw = buf.format_finite(x);
    let unsigned_raw = raw.strip_prefix('-').unwrap_or(raw);

    let (mantissa_raw, exp_opt) = match unsigned_raw.split_once('e') {
        Some((m, e)) => (
            m,
            Some(
                e.parse::<i32>()
                    .map_err(|err| WireError::Serialization(err.to_string()))?,
            ),
        ),
        None => (unsigned_raw, None),
    };

    let (int_part, frac_part) = mantissa_raw.split_once('.').unwrap_or((mantissa_raw, ""));
    let digits_all = format!("{int_part}{frac_part}");
    let stripped_leading = digits_all.trim_start_matches('0');
    let leading_zeros = digits_all.len() - stripped_leading.len();
    let digits = stripped_leading.trim_end_matches('0');
    let digits = if digits.is_empty() { "0" } else { digits };

    let base_exp = exp_opt.unwrap_or(0);
    let n = (int_part.len() as i32) + base_exp - (leading_zeros as i32);
    let k = digits.len() as i32;

    let mut out = String::new();
    if x.is_sign_negative() {
        out.push('-');
    }

    if k <= n && n <= 21 {
        out.push_str(digits);
        out.push_str(&"0".repeat((n - k) as usize));
    } else if 0 < n && n <= 21 {
        let idx = n as usize;
        out.push_str(&digits[..idx]);
        out.push('.');
        out.push_str(&digits[idx..]);
    } else if -6 < n && n <= 0 {
        out.push_str("0.");
        let zeros = (-n) as usize;
        if zeros > 0 {
            out.push_str(&"0".repeat(zeros));
        }
        out.push_str(digits);
    } else {
        let e = n - 1;
        out.push_str(&digits[..1]);
        if k > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        out.push('e');
        out.push(if e >= 0 { '+' } else { '-' });
        out.push_str(&e.abs().to_string());
    }

    Ok(out)
}

/// Parse canonical wire bytes into an envelope.
pub fn parse_wire_bytes(data: &[u8]) -> Result<Envelope, WireError> {
    if data.len() < HEADER_SIZE + 4 {
        return Err(WireError::TooShort(data.len()));
    }

    let mut offset = 0;

    let magic = &data[offset..offset + 4];
    if magic != &WIRE_MAGIC {
        return Err(WireError::BadMagic);
    }
    offset += 4;

    let version = u16::from_be_bytes([data[offset], data[offset + 1]]);
    if version != WIRE_VERSION {
        return Err(WireError::BadVersion(version));
    }
    offset += 2;

    let intent_id = u16::from_be_bytes([data[offset], data[offset + 1]]);
    let intent = id_to_intent(intent_id)
        .ok_or(WireError::UnknownIntentId(intent_id))?
        .to_string();
    offset += 2;

    let timestamp_ms = u64::from_be_bytes([
        data[offset], data[offset + 1], data[offset + 2], data[offset + 3],
        data[offset + 4], data[offset + 5], data[offset + 6], data[offset + 7],
    ]);
    offset += 8;

    let mut nonce = [0u8; 16];
    nonce.copy_from_slice(&data[offset..offset + 16]);
    offset += 16;

    let mut sender_did_hash = [0u8; 32];
    sender_did_hash.copy_from_slice(&data[offset..offset + 32]);
    offset += 32;

    let mut recipient_did_hash = [0u8; 32];
    recipient_did_hash.copy_from_slice(&data[offset..offset + 32]);
    offset += 32;

    let payload_len = u32::from_be_bytes([
        data[offset], data[offset + 1], data[offset + 2], data[offset + 3],
    ]) as usize;
    offset += 4;

    if data.len() < offset + payload_len {
        return Err(WireError::TruncatedPayload);
    }

    let payload: Value = serde_json::from_slice(&data[offset..offset + payload_len])
        .map_err(|e| WireError::Deserialization(e.to_string()))?;

    Ok(Envelope {
        intent,
        timestamp_ms,
        nonce,
        sender_did_hash,
        recipient_did_hash,
        payload,
    })
}

#[derive(Debug, thiserror::Error)]
pub enum WireError {
    #[error("Wire message too short: {0} bytes")]
    TooShort(usize),
    #[error("Bad magic bytes")]
    BadMagic,
    #[error("Unsupported version: {0:#06x}")]
    BadVersion(u16),
    #[error("Unknown intent: {0}")]
    UnknownIntent(String),
    #[error("Unknown intent id: {0}")]
    UnknownIntentId(u16),
    #[error("Truncated payload")]
    TruncatedPayload,
    #[error("Serialization error: {0}")]
    Serialization(String),
    #[error("Deserialization error: {0}")]
    Deserialization(String),
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn sample() -> Envelope {
        Envelope {
            intent: "PROPOSE".to_string(),
            timestamp_ms: 1773168000000,
            nonce: [0u8; 16],
            sender_did_hash: [1u8; 32],
            recipient_did_hash: [2u8; 32],
            payload: json!({"task": "test"}),
        }
    }

    #[test]
    fn test_header_size() {
        let wire = canonical_wire_bytes(&sample()).unwrap();
        assert!(wire.len() >= HEADER_SIZE + 4);
    }

    #[test]
    fn test_magic() {
        let wire = canonical_wire_bytes(&sample()).unwrap();
        assert_eq!(&wire[0..4], b"VIRE");
    }

    #[test]
    fn test_version() {
        let wire = canonical_wire_bytes(&sample()).unwrap();
        let v = u16::from_be_bytes([wire[4], wire[5]]);
        assert_eq!(v, WIRE_VERSION);
    }

    #[test]
    fn test_roundtrip() {
        let env = sample();
        let wire = canonical_wire_bytes(&env).unwrap();
        let parsed = parse_wire_bytes(&wire).unwrap();
        assert_eq!(parsed.intent, env.intent);
        assert_eq!(parsed.timestamp_ms, env.timestamp_ms);
        assert_eq!(parsed.payload, env.payload);
    }

    #[test]
    fn test_bad_magic() {
        let mut wire = canonical_wire_bytes(&sample()).unwrap();
        wire[0] = b'X';
        assert!(matches!(parse_wire_bytes(&wire), Err(WireError::BadMagic)));
    }

    #[test]
    fn test_rfc8785_numbers() {
        // RFC 8785 Appendix B: IEEE-754 bit pattern -> canonical text.
        let cases: &[(u64, &str)] = &[
            (0x0000000000000000, "0"),
            (0x8000000000000000, "0"),
            (0x0000000000000001, "5e-324"),
            (0x7fefffffffffffff, "1.7976931348623157e+308"),
            (0x4340000000000000, "9007199254740992"),
            (0x4430000000000000, "295147905179352830000"),
            (0x44b52d02c7e14af6, "1e+23"),
            (0x444b1ae4d6e2ef50, "1e+21"),
            (0x3eb0c6f7a0b5ed8c, "9.999999999999997e-7"),
            (0x3eb0c6f7a0b5ed8d, "0.000001"),
            (0x41b3de4355555553, "333333333.3333332"),
            (0xbecbf647612f3696, "-0.0000033333333333333333"),
            (0x43143ff3c1cb0959, "1424953923781206.2"),
        ];
        for (bits, expected) in cases {
            assert_eq!(format_f64(f64::from_bits(*bits)).unwrap(), *expected, "bits {bits:#018x}");
        }
        assert!(format_f64(f64::NAN).is_err());
        assert!(format_f64(f64::INFINITY).is_err());
    }

    #[test]
    fn test_jcs_numbers_and_unicode() {
        // Mirrors tests/conformance/vectors_pending/002_jcs_numbers_unicode.json.
        let v = serde_json::json!({
            "whole": 3.0,
            "neg_zero": -0.0,
            "big": 1e21,
            "tiny": 1e-7,
            "\u{E000}": 1,
            "\u{1F600}": 2,
            "cafe\u{301}": 3,
        });
        let out = String::from_utf8(jcs_serialize(&v).unwrap()).unwrap();
        // UTF-16 order puts the surrogate pair (U+1F600) before U+E000.
        assert_eq!(
            out,
            "{\"big\":1e+21,\"caf\u{E9}\":3,\"neg_zero\":0,\"tiny\":1e-7,\"whole\":3,\"\u{1F600}\":2,\"\u{E000}\":1}"
        );
    }

    #[test]
    fn test_jcs_rejects_nfc_duplicates_and_inexact_integers() {
        let dup = serde_json::json!({ "\u{E9}": 1, "e\u{301}": 2 });
        assert!(jcs_serialize(&dup).is_err());
        let inexact: Value = serde_json::from_str("[9007199254740993]").unwrap();
        assert!(jcs_serialize(&inexact).is_err());
        let exact: Value = serde_json::from_str("[9007199254740992]").unwrap();
        assert_eq!(jcs_serialize(&exact).unwrap(), b"[9007199254740992]".to_vec());
    }

    #[test]
    fn test_jcs_string_escaping() {
        let v = serde_json::json!(["\u{20AC}$\u{F}\nA'B\"\\\\\"/"]);
        let out = String::from_utf8(jcs_serialize(&v).unwrap()).unwrap();
        assert_eq!(out, "[\"\u{20AC}$\\u000f\\nA'B\\\"\\\\\\\\\\\"/\"]");
    }

    #[test]
    #[test]
    fn test_jcs_sorts_keys() {
        let out = jcs_serialize(&json!({"b": 1, "a": 2})).unwrap();
        assert_eq!(out, b"{\"a\":2,\"b\":1}");
    }

    #[test]
    fn test_intent_mapping() {
        assert_eq!(intent_to_id("PROPOSE"), Some(2));
        assert_eq!(id_to_intent(2), Some("PROPOSE"));
        assert_eq!(intent_to_id("UNKNOWN"), None);
    }
}
