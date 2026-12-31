import unittest

from engineering_bridge.acoustic_codec import (
    AcousticError, Tone, acoustic_negotiate, build_transcript, decode_frame,
    encode_frame,
)


class TestAcousticCodecSimulation(unittest.TestCase):
    def test_negotiation_requires_capability_and_consent(self):
        self.assertEqual(acoustic_negotiate(local_supports_acoustic=True,
                                            peer_supports_acoustic=True,
                                            consent=True)["mode"], "acoustic")
        no_consent = acoustic_negotiate(local_supports_acoustic=True,
                                        peer_supports_acoustic=True, consent=False)
        self.assertEqual(no_consent["mode"], "speech")
        self.assertIn("no_consent", no_consent["reasons"])
        cap = acoustic_negotiate(local_supports_acoustic=False,
                                 peer_supports_acoustic=True, consent=True)
        self.assertEqual(cap["mode"], "speech")
        self.assertIn("capability_missing", cap["reasons"])
        with self.assertRaises(AcousticError):
            acoustic_negotiate(local_supports_acoustic="yes", peer_supports_acoustic=True,
                               consent=True)

    def test_encode_requires_explicit_consent(self):
        with self.assertRaises(AcousticError):
            encode_frame(b"hello", consent=False)
        with self.assertRaises(AcousticError):
            encode_frame(b"hello", consent="yes")

    def test_roundtrip_simulation(self):
        for payload in (b"", b"hello", bytes(range(0, 60)), "tést ✓".encode("utf-8")):
            tones = encode_frame(payload, consent=True)
            self.assertGreater(len(tones), 0)
            self.assertEqual(decode_frame(tones), payload)

    def test_corrupted_tone_rejected(self):
        tones = encode_frame(b"agent-bridge", consent=True)
        bad = list(tones)
        bad[-1] = Tone(1999.0, bad[-1].duration_ms)
        with self.assertRaises(AcousticError):
            decode_frame(bad)

    def test_truncated_and_bad_preamble_rejected(self):
        tones = encode_frame(b"payload", consent=True)
        with self.assertRaises(AcousticError):
            decode_frame(tones[:10])
        bad = list(tones)
        bad[0] = Tone(1700.0, bad[0].duration_ms)
        with self.assertRaises(AcousticError):
            decode_frame(bad)

    def test_payload_corruption_detected_by_tag(self):
        tones = encode_frame(b"abcd", consent=True)
        body = list(tones)
        # flip 2 bits of the first payload symbol byte while preserving tone validity
        from engineering_bridge.acoustic_codec import TONE_FREQS
        sym_to_freq = {s: f for s, f in TONE_FREQS.items()}
        idx = 4 + 7 * 4  # first payload byte after preamble+magic+version+length
        current = body[idx].freq_hz
        cur_sym = [s for s, f in TONE_FREQS.items() if f == current][0]
        body[idx] = Tone(sym_to_freq[cur_sym ^ 0x01], body[idx].duration_ms)
        with self.assertRaises(AcousticError):
            decode_frame(body)

    def test_inconsistent_duration_rejected(self):
        tones = encode_frame(b"x", consent=True)
        bad = list(tones)
        bad[-1] = Tone(bad[-1].freq_hz, 30.0)
        with self.assertRaises(AcousticError):
            decode_frame(bad)

    def test_tone_bounds_and_transcript(self):
        with self.assertRaises(AcousticError):
            encode_frame(b"x", consent=True, duration_ms=0)
        self.assertIn("acoustic", build_transcript(b"hello"))
        with self.assertRaises(AcousticError):
            build_transcript(b"\xff\xfe")


if __name__ == "__main__":
    unittest.main()
