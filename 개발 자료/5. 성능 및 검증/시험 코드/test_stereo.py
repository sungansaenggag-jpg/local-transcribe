import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np
from scipy.signal import correlate

from audio_input import decode, inspect_audio
from runtime import BASE, ffbin


def pcm(path):
    with wave.open(str(path), "rb") as reader:
        return np.frombuffer(reader.readframes(reader.getnframes()), "<i2").astype(np.float64)


class StereoTimingTest(unittest.TestCase):
    def test_aac_keeps_both_sides_and_three_time_anchors(self):
        source = pcm(BASE / "시험 음성" / "06-한국어-숫자와고유명사.wav")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stereo = np.zeros((len(source), 2), dtype="<i2")
            third = len(source) // 3
            stereo[:third, 0] = source[:third]
            stereo[third:2*third, 1] = source[third:2*third]
            stereo[2*third:, 0] = source[2*third:]
            wav = folder / "좌우 분리.wav"
            with wave.open(str(wav), "wb") as writer:
                writer.setparams((2, 2, 16000, 0, "NONE", ""))
                writer.writeframes(stereo.tobytes())
            aac = folder / "좌우 분리.m4a"
            subprocess.run([ffbin() / "ffmpeg.exe", "-v", "error", "-i", wav, "-c:a", "aac",
                            "-b:a", "128k", aac], check=True)
            info = inspect_audio(str(aac))
            self.assertEqual(info["channels"], 2)
            dest = folder / "작업.wav"
            duration = decode(info, dest)
            self.assertLess(abs(duration - len(source)/16), 70)
            decoded = pcm(dest)
            for block in range(3):
                # Take the loudest half-second window in this third; search +/-100 ms.
                starts = range(block*third+1600, (block+1)*third-10000, 8000)
                pos = max(starts, key=lambda i: np.linalg.norm(source[i:i+8000]))
                ref = source[pos:pos+8000]
                window = decoded[pos-1600:pos+len(ref)+1600]
                best = int(np.argmax(correlate(window, ref, mode="valid", method="fft")))
                matched = window[best:best+len(ref)]
                similarity = np.corrcoef(ref, matched)[0, 1]
                self.assertGreater(similarity, 0.90, f"block={block} similarity={similarity}")
                self.assertLessEqual(abs(best-1600)/16, 40, f"block={block} lag")
