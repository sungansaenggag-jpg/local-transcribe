import tempfile
import unittest
from pathlib import Path

from outputs import export_revision, render
from runtime import FORMATS, Problem


class OutputTests(unittest.TestCase):
    segments = [dict(start_ms=3, end_ms=1050, text="*말* [링크](주소) <태그> & 1."),
                dict(start_ms=2000, end_ms=4000, text="다음")]

    def test_render(self):
        self.assertEqual(render(self.segments, "txt").decode().splitlines(),
                         [s["text"] for s in self.segments])
        md = render(self.segments, "md").decode()
        self.assertIn(r"\*말\* \[링크\]\(주소\)", md)
        self.assertIn("&lt;태그", md)
        self.assertIn("00:00:00,003 --> 00:00:01,050", render(self.segments, "srt").decode())

    def test_two_speakers_use_their_own_text_and_times(self):
        segment = dict(text="안녕 네", start_ms=0, end_ms=1000, speaker="A", units=[
            dict(char_start=0, char_end=2, start_ms=30, end_ms=430, speaker="A"),
            dict(char_start=3, char_end=4, start_ms=550, end_ms=980, speaker="B")])
        for fmt in FORMATS:
            output = render([segment], fmt).decode()
            self.assertIn("[A] 안녕", output)
            self.assertIn("[B] 네", output)
            self.assertIn("00:00:00" + ("," if fmt == "srt" else ".") + "550", output)
        segment["units"][1].update(start_ms=None, end_ms=None, speaker=None)
        self.assertIn("[화자 미상] 안녕 네", render([segment], "txt").decode())

    def test_publish_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            revision = dict(revision_id="test", segments=self.segments)
            self.assertEqual(export_revision(folder, dict(segments=[]), FORMATS), {})
            files = export_revision(folder, revision, FORMATS)
            self.assertEqual(files, export_revision(folder, revision, FORMATS))
            edited = Path(files["md"])
            edited.write_bytes(b"user edit")
            with self.assertRaises(Problem):
                export_revision(folder, revision, ["md"])
            self.assertEqual(edited.read_bytes(), b"user edit")
