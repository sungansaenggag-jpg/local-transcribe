from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from jobs import checkpoint, existing, job_uuid, lookup, save
from locking import locked
from runtime import Problem, ensure_ready


class JobTests(unittest.TestCase):
    def test_empty_transcript_with_speaker_activity_preserves_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            state = dict(revision_id=None, job_id=folder.name, model_revision="m", effective_settings={},
                         input_sha256="sha", source={"track": 0})
            draft = {"segments": []}
            checkpoint(folder, state, draft, "transcribe")
            self.assertEqual(state["notice"], "NO_SPEECH")
            derived = draft | {"speaker_turns": [dict(start_ms=100, end_ms=800, speaker="SPEAKER_00")]}
            checkpoint(folder, state, derived, "speakers")
            self.assertEqual(state["notice"], "NO_TRANSCRIPT")
            self.assertTrue(Path(state["checkpoints"]["transcribe"]["json"]).is_file())

    def test_missing_model_and_invalid_id(self):
        with self.assertRaises(Problem) as missing:
            ensure_ready({"model_missing": {"turbo": ["model.bin"]}}, "turbo")
        self.assertEqual(missing.exception.info["code"], "MODEL_MISSING")
        for name in ["../other", None, {}, 5]:
            with self.assertRaises(Problem):
                job_uuid(name)

    def test_only_orphaned_running_state_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            state = dict(status="running", stage="transcribe")
            save(folder, state)
            with locked(folder / ".owner"):
                self.assertEqual(existing(folder)["status"], "running")
            self.assertEqual(existing(folder)["status"], "interrupted")

    def test_export_checks_revision_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp, patch("jobs.RUNS", Path(tmp)):
            job = str(uuid4())
            folder = Path(tmp) / job
            folder.mkdir()
            rev = str(uuid4())
            result = folder / (rev + ".json")
            result.write_bytes(b"user content")
            save(folder, dict(job_id=job, status="completed", revision_id=rev, files={"json": str(result)},
                              effective_settings={"export": []}, result_sha256="original"))
            for rev in ("stale", rev):
                with self.assertRaises(Problem) as error:
                    lookup(dict(job_id=job, revision_id=rev), export=True)
                self.assertEqual(error.exception.info["code"], "REVISION_CONFLICT")
            self.assertEqual(result.read_bytes(), b"user content")
