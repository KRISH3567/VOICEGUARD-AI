"""Unit tests for the acoustic voiceprint baseline in backend/voiceprint.py."""
from __future__ import annotations

import io
import math
from pathlib import Path
import struct
import sys
import unittest
import wave

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from voiceprint import (
    EMBEDDING_SIZE,
    MATCH_THRESHOLD,
    _read_wav_samples,
    _resample,
    compare_embeddings,
    cosine_similarity,
    extract_embedding,
)


def make_pcm_wav(
    samples: list[float],
    sample_rate: int = 16000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for value in samples:
            clamped = max(-1.0, min(1.0, value))
            if sample_width == 1:
                frames.append(max(0, min(255, int(round(clamped * 127.0 + 128.0)))))
            elif sample_width == 2:
                frames.extend(struct.pack("<h", int(round(clamped * 32767.0))))
            elif sample_width == 4:
                frames.extend(struct.pack("<i", int(round(clamped * 2147483647.0))))
            else:
                raise ValueError(f"Unsupported sample_width: {sample_width}")
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def sine_samples(freq_hz: float, duration_s: float = 0.25, sample_rate: int = 16000) -> list[float]:
    count = int(sample_rate * duration_s)
    return [0.6 * math.sin(2.0 * math.pi * freq_hz * i / sample_rate) for i in range(count)]


class VoiceprintTests(unittest.TestCase):
    def test_extract_embedding_returns_normalized_vector(self) -> None:
        wav_bytes = make_pcm_wav(sine_samples(220.0))
        vec = extract_embedding(wav_bytes)
        self.assertEqual(len(vec), EMBEDDING_SIZE)
        mean = sum(vec) / len(vec)
        norm = math.sqrt(sum(v * v for v in vec))
        self.assertAlmostEqual(mean, 0.0, places=5)
        self.assertAlmostEqual(norm, 1.0, places=4)

    def test_extract_embedding_supports_stereo_and_8bit_and_32bit_pcm(self) -> None:
        mono = sine_samples(330.0, duration_s=0.1)
        stereo = [sample for s in mono for sample in (s, -s * 0.5)]
        vec_8 = extract_embedding(make_pcm_wav(mono, sample_width=1))
        vec_32 = extract_embedding(make_pcm_wav(mono, sample_width=4))
        vec_stereo = extract_embedding(make_pcm_wav(stereo, channels=2, sample_width=2))
        self.assertEqual(len(vec_8), EMBEDDING_SIZE)
        self.assertEqual(len(vec_32), EMBEDDING_SIZE)
        self.assertEqual(len(vec_stereo), EMBEDDING_SIZE)

    def test_resample_pads_short_inputs_and_downsamples_long_inputs(self) -> None:
        padded = _resample([0.25, -0.25], target_size=16)
        self.assertEqual(len(padded), 16)
        self.assertEqual(padded[:2], [0.25, -0.25])
        self.assertEqual(padded[2:], [0.0] * 14)

        downsampled = _resample(list(range(100)), target_size=10)
        self.assertEqual(len(downsampled), 10)
        self.assertEqual(downsampled[0], 0)
        self.assertGreater(downsampled[-1], 80)

    def test_resample_empty_returns_zeros(self) -> None:
        self.assertEqual(_resample([], target_size=8), [0.0] * 8)

    def test_read_wav_samples_rejects_invalid_bytes_and_width(self) -> None:
        with self.assertRaises(wave.Error):
            _read_wav_samples(b"not-a-wav")

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(3)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00\x00" * 10)
        with self.assertRaises(ValueError):
            _read_wav_samples(buf.getvalue())

    def test_cosine_similarity_identities_and_validation(self) -> None:
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0, places=6)
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0, places=6)
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [-1.0, 0.0]), -1.0, places=6)
        with self.assertRaises(ValueError):
            cosine_similarity([], [])
        with self.assertRaises(ValueError):
            cosine_similarity([1.0], [1.0, 2.0])

    def test_compare_embeddings_threshold_behavior(self) -> None:
        tone_a = extract_embedding(make_pcm_wav(sine_samples(180.0)))
        tone_b = extract_embedding(make_pcm_wav(sine_samples(2400.0)))

        same = compare_embeddings(tone_a, tone_a)
        self.assertTrue(same["match"])
        self.assertGreaterEqual(same["score"], MATCH_THRESHOLD)

        different = compare_embeddings(tone_a, tone_b, threshold=0.9999)
        self.assertFalse(different["match"])
        self.assertIn("does not match", different["message"])


    def test_extract_embedding_silence_returns_zero_vector(self) -> None:
        silence = make_pcm_wav([0.0] * 1024)
        vec = extract_embedding(silence)
        self.assertEqual(vec, [0.0] * EMBEDDING_SIZE)

if __name__ == "__main__":
    unittest.main()