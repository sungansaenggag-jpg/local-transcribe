"""Prevent full transcript leakage, unapproved edits and overwrite regressions in the skill."""
import argparse
from pathlib import Path
import json
import runpy
import subprocess
import sys
import tempfile
import unittest

HELPER = Path(__file__).resolve().parents[2] / "8. 에이전트 스킬/local-transcribe/scripts/transcribe.py"
SKILL = runpy.run_path(str(HELPER))


class TranscriptionSkillTests(unittest.TestCase):
    def test_review_is_paged_and_text_is_opt_in(self):
        regions = [dict(start_ms=i, end_ms=i+1, signals=[dict(reason="text_repetition", text="private")])
                   for i in range(10)]
        comparison = dict(before="a"*500, after="b"*500, apply_blocks=[], before_includes_context=False)
        response = dict(regions=regions, coverage_level="unit_and_segment",
                        candidate=dict(candidate_id="id", request={}, comparison=comparison),
                        candidate_quality=dict(regions=[]))
        args = argparse.Namespace(compare=False, offset=2)
        out = SKILL["compact"]("review", response, args)
        self.assertEqual(([r["start_ms"] for r in out["regions"]], out["next_offset"]), (list(range(2,7)),7))
        self.assertNotIn("private", json.dumps(out))
        self.assertFalse({"before","after","candidate"} & out.keys())
        args.compare = True
        out = SKILL["compact"]("review", response, args)
        self.assertEqual(out["before"], "a"*300 + "…")
        self.assertEqual(out["after"], "b"*300 + "…")

    def test_copy_to_new_file_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/"source.md"
            target = Path(folder)/"회의록.md"
            source.write_bytes(b"one")
            copied = Path(SKILL["copy_export"]({"md":source},"md",target))
            self.assertTrue(copied.samefile(target))
            source.write_bytes(b"two")
            with self.assertRaises(FileExistsError):
                SKILL["copy_export"]({"md":source},"md",target)
            self.assertEqual(target.read_bytes(), b"one")

    def test_edit_needs_matching_approval_target(self):
        for command,field in (("apply-candidate","candidate_id"),("restore-revision","revision_id")):
            for flags in ([],["--approved-target","different"]):
                with self.subTest(command=command,flags=flags):
                    proc = subprocess.run([sys.executable,"-I","-B",HELPER,command,"--stdin",*flags],
                                          input=json.dumps({field:"selected"}).encode(),capture_output=True)
                    self.assertEqual(proc.returncode,2)
                    self.assertIn("--approved-target",json.loads(proc.stdout)["error"]["message"])
