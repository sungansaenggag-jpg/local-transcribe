from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from jobs import save
from outputs import checksum, json_bytes, publish
from revisions import edit
from runtime import Problem


class RevisionTests(unittest.TestCase):
    def test_failed_export_cannot_switch_head(self):
        job,rev = str(uuid4()),str(uuid4())
        with tempfile.TemporaryDirectory() as tmp, patch("quality.RUNS",Path(tmp)):
            folder = Path(tmp)/job
            folder.mkdir()
            path = folder/f"{rev}.json"
            publish(path,json_bytes(dict(segments=[], job_id=job, revision_id=rev)))
            save(folder,dict(job_id=job,status="completed",revision_id=rev,files={"json":str(path)},
                             result_sha256=checksum(path),effective_settings={"export":["txt"]}))
            with patch("revisions.export_revision",side_effect=OSError("disk full")), self.assertRaises(OSError):
                edit(dict(job_id=job,expected_revision_id=rev,revision_id=rev),"restore-revision")
            from jobs import read_json
            self.assertEqual(read_json(folder/"job.json")["revision_id"],rev)

    def test_invalid_job_cannot_escape_runs(self):
        with self.assertRaises(Problem):
            edit(dict(job_id="../",expected_revision_id=str(uuid4()),candidate_id=str(uuid4())),"apply-candidate")
