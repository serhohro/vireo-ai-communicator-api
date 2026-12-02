/**
 * Cross-language conformance over EVERY shared vector in
 * tests/conformance/vectors/ (and vectors_pending/ when
 * VIREO_INCLUDE_PENDING=1 — see docs/CROSS_LANGUAGE_CONFORMANCE.md).
 */
import * as fs from 'fs';
import * as path from 'path';
import { WireFormat, normalizeNfc } from '../src/wire_format';
import { blake2b256, toHex } from '../src/crypto';
import type { MessageEnvelope } from '../src/types';

const ROOT = path.resolve(__dirname, '../../../tests/conformance');
const dirs = [path.join(ROOT, 'vectors')];
if (process.env.VIREO_INCLUDE_PENDING === '1') {
  dirs.push(path.join(ROOT, 'vectors_pending'));
}
const files = dirs
  .filter((d) => fs.existsSync(d))
  .flatMap((d) => fs.readdirSync(d).filter((f) => f.endsWith('.json')).sort().map((f) => path.join(d, f)));

function envelopeFor(v: any): MessageEnvelope {
  return {
    header: {
      type: v.input_fields.intent.toLowerCase(),
      intent: v.input_fields.intent,
      version: '3.1.0',
      messageId: v.id,
      timestamp: new Date(v.input_fields.timestamp_ms),
      timestampMs: v.input_fields.timestamp_ms,
      sender: v.input_fields.sender_did,
      receiver: v.input_fields.recipient_did,
      nonce: v.input_fields.nonce_hex,
      ttlSeconds: 300,
      priority: 0,
      flags: [],
    },
    body: {
      contentType: 'application/json',
      data: { type: 'object', value: v.input_fields.payload },
      metadata: {},
      size: 0,
    },
  } as MessageEnvelope;
}

describe('conformance vectors', () => {
  test('at least one vector is present', () => {
    expect(files.length).toBeGreaterThan(0);
  });

  for (const file of files) {
    const v = JSON.parse(fs.readFileSync(file, 'utf8'));
    describe(v.id, () => {
      const bytes = WireFormat.serialize(envelopeFor(v));
      test('canonical bytes match Python', () => {
        expect(toHex(bytes)).toBe(v.expected_outputs.canonical_bytes_hex);
        expect(bytes.length).toBe(v.expected_outputs.canonical_bytes_len);
      });
      test('wire hash matches Python', () => {
        expect(toHex(blake2b256(bytes))).toBe(v.expected_outputs.wire_hash_hex);
      });
    });
  }
});

const ACUTE = String.fromCharCode(0x301);   // combining acute accent
const E_ACUTE = String.fromCharCode(0xe9);  // precomposed e-acute

describe('Vireo NFC profile', () => {
  test('normalizes keys and values', () => {
    const out = normalizeNfc({ ['cafe' + ACUTE]: 'e' + ACUTE }) as Record<string, string>;
    expect(Object.keys(out)).toEqual(['caf' + E_ACUTE]);
    expect(out['caf' + E_ACUTE]).toBe(E_ACUTE);
  });
  test('rejects keys colliding after NFC', () => {
    expect(() => normalizeNfc({ [E_ACUTE]: 1, ['e' + ACUTE]: 2 })).toThrow(/duplicate key/);
  });
  test('keeps __proto__ as a plain key', () => {
    const out = normalizeNfc(JSON.parse('{"__proto__": 1}')) as object;
    expect(Object.keys(out)).toEqual(['__proto__']);
  });
});
