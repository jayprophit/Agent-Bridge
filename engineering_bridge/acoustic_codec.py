"""Acoustic AI communication codec — SOFTWARE SIMULATION ONLY (Batch 29).

This module implements a framed 4-FSK tone codec at the level of symbolic tone
events (frequency_hz, duration_ms). It does NOT access microphones or speakers,
does NOT emit sound, and is NOT qualified as interoperable with GibberLink or
ggwave on real hardware. It is a deterministic, testable protocol skeleton for
future hardware adapters.

Safety/consent:
- acoustic_negotiate() requires explicit consent and mutual capability, and
  falls back to speech otherwise.
- encode_frame() refuses to run unless consent=True.

Frame: preamble [SYNC]*4, magic b"ABAC" (4 bytes), version 1 byte, payload
length 2 bytes big-endian, payload, truncated SHA-256 tag (4 bytes).
Each byte is emitted as 4 two-bit symbols (MSB first); each symbol maps to a
distinct tone frequency. Stdlib only.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

MAGIC = b"ABAC"
VERSION = 1
MAX_PAYLOAD = 65535
MIN_FREQ = 300.0
MAX_FREQ = 8000.0  # audible-range bound; not an ultrasonic claim
MAX_DURATION_MS = 200.0
MIN_DURATION_MS = 1.0
TONE_FREQS = {0: 1800.0, 1: 2400.0, 2: 3000.0, 3: 3600.0}
SYNC_FREQ = 1500.0
SYNC_TONES = 4


class AcousticError(ValueError):
    pass


@dataclass(frozen=True)
class Tone:
    freq_hz: float
    duration_ms: float


def _validate_tone(t: Tone) -> None:
    if not isinstance(t, Tone):
        raise AcousticError("invalid tone object")
    if not isinstance(t.freq_hz, (int, float)) or not (MIN_FREQ <= t.freq_hz <= MAX_FREQ):
        raise AcousticError("tone frequency out of range")
    if not isinstance(t.duration_ms, (int, float)) or not (
            MIN_DURATION_MS <= t.duration_ms <= MAX_DURATION_MS):
        raise AcousticError("tone duration out of range")


def acoustic_negotiate(*, local_supports_acoustic: bool, peer_supports_acoustic: bool,
                       consent: bool) -> dict[str, Any]:
    """Mode negotiation between speech and acoustic data."""
    if not isinstance(local_supports_acoustic, bool) or not isinstance(
            peer_supports_acoustic, bool) or not isinstance(consent, bool):
        raise AcousticError("negotiation flags must be bool")
    mode = "acoustic" if (local_supports_acoustic and peer_supports_acoustic and consent) else "speech"
    reasons = []
    if not consent:
        reasons.append("no_consent")
    if not local_supports_acoustic or not peer_supports_acoustic:
        reasons.append("capability_missing")
    return {"mode": mode, "fallback_mode": "speech", "reasons": reasons}


def _frame_bytes(payload: bytes) -> bytes:
    if not isinstance(payload, (bytes, bytearray)):
        raise AcousticError("payload must be bytes")
    payload = bytes(payload)
    if len(payload) > MAX_PAYLOAD:
        raise AcousticError("payload exceeds frame limit")
    tag = hashlib.sha256(payload).digest()[:4]
    return MAGIC + bytes([VERSION]) + len(payload).to_bytes(2, "big") + payload + tag


def encode_frame(payload: bytes, *, consent: bool, duration_ms: float = 20.0) -> list[Tone]:
    if consent is not True:
        raise AcousticError("explicit acoustic consent required")
    if not isinstance(duration_ms, (int, float)) or isinstance(duration_ms, bool) or not (
            MIN_DURATION_MS <= duration_ms <= MAX_DURATION_MS):
        raise AcousticError("invalid tone duration")
    raw = _frame_bytes(payload)
    tones: list[Tone] = [Tone(SYNC_FREQ, float(duration_ms)) for _ in range(SYNC_TONES)]
    for b in raw:
        for shift in (6, 4, 2, 0):
            sym = (b >> shift) & 0x03
            tones.append(Tone(TONE_FREQS[sym], float(duration_ms)))
    return tones


def decode_frame(tones: list[Tone]) -> bytes:
    """Decode ideal symbolic tones; rejects malformed/corrupted frames."""
    if not isinstance(tones, list):
        raise AcousticError("tones must be list")
    if len(tones) < SYNC_TONES + 7 * 4:
        raise AcousticError("frame too short")
    for t in tones:
        _validate_tone(t)
    for i in range(SYNC_TONES):
        if tones[i].freq_hz != SYNC_FREQ:
            raise AcousticError("bad preamble")
    dur = tones[0].duration_ms
    if any(t.duration_ms != dur for t in tones):
        raise AcousticError("inconsistent tone duration")
    freq_to_sym = {f: s for s, f in TONE_FREQS.items()}
    body = tones[SYNC_TONES:]
    if len(body) % 4 != 0:
        raise AcousticError("truncated symbol stream")
    raw = bytearray()
    for i in range(0, len(body), 4):
        byte = 0
        for t in body[i:i + 4]:
            if t.freq_hz not in freq_to_sym:
                raise AcousticError("unknown tone frequency")
            byte = (byte << 2) | freq_to_sym[t.freq_hz]
        raw.append(byte)
    raw = bytes(raw)
    if len(raw) < 11:
        raise AcousticError("frame too short")
    if raw[:4] != MAGIC:
        raise AcousticError("bad magic")
    if raw[4] != VERSION:
        raise AcousticError("unsupported frame version")
    length = int.from_bytes(raw[5:7], "big")
    if len(raw) != 7 + length + 4:
        raise AcousticError("length mismatch")
    payload = raw[7:7 + length]
    tag = raw[7 + length:7 + length + 4]
    if hashlib.sha256(payload).digest()[:4] != tag:
        raise AcousticError("integrity tag mismatch")
    return payload


def build_transcript(payload: bytes) -> str:
    """Human-readable transcript for audit (payload is shown as JSON string)."""
    if not isinstance(payload, (bytes, bytearray)):
        raise AcousticError("payload must be bytes")
    try:
        text = bytes(payload).decode("utf-8")
    except UnicodeDecodeError:
        raise AcousticError("payload is not valid UTF-8 text for transcript")
    return '{"modality":"acoustic","encoding":"utf-8","length":%d,"text":%s}' % (
        len(payload), __import__("json").dumps(text))
