import subprocess
import tempfile
import unittest
from pathlib import Path

from audio_input import decode, inspect_audio
from runtime import BASE, Problem, ffbin


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.wav = BASE / "시험 음성" / "06-한국어-숫자와고유명사.wav"

    def make(self, name, *options):
        dest = self.root / name
        subprocess.run([ffbin() / "ffmpeg.exe", "-v", "error", "-i", self.wav,
                        *options, dest], check=True)
        return dest

    def test_formats_and_duration(self):
        targets = [self.wav, self.make("시험 공백.mp3", "-c:a", "libmp3lame"),
                   self.make("시험 공백.m4a", "-c:a", "aac")]
        for i, path in enumerate(targets):
            info = inspect_audio(str(path))
            self.assertLess(abs(decode(info, self.root / f"decoded{i}.wav") - 36880), 70)

    def test_rejections(self):
        bad = self.root / "bad.wav"
        bad.write_bytes(b"broken")
        for path, reason in [(bad, "unreadable"),
                             (self.make("multi.m4a", "-map", "0:a", "-map", "0:a"), "track_count"),
                             (self.make("alac.m4a", "-c:a", "alac"), "codec")]:
            with self.subTest(reason=reason), self.assertRaises(Problem) as caught:
                inspect_audio(str(path))
            self.assertEqual(caught.exception.info["reason"], reason)
