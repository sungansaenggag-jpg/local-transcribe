import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
import unittest
from uuid import uuid4

from job_artifacts import paths, verified, verified_json
from jobs import existing, save
from outputs import checksum, json_bytes, render, verify_exports
from quality import revision
from runtime import Problem


class RelocatedJobTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job, self.rev = str(uuid4()), str(uuid4())
        self.folder = Path(temp.name) / "runs" / self.job
        self.folder.mkdir(parents=True)
        self.file = self.folder / (self.rev + ".json")
        self.result = dict(job_id=self.job, revision_id=self.rev,
                           segments=[dict(start_ms=0, end_ms=100, text="시험")])
        self.file.write_bytes(json_bytes(self.result))
        self.old = PureWindowsPath("R:/옛 계정/프로그램/runs") / self.job
        self.raw = dict(job_id=self.job, revision_id=self.rev, status="completed",
                        files={"json":str(self.old / self.file.name)},
                        result_sha256=checksum(self.file), source={"path":"R:/원음.wav"})

    def reason(self, reason, call, *args):
        with self.assertRaises(Problem) as error:
            call(*args)
        self.assertEqual(error.exception.info["reason"], reason)

    def test_read_only_then_atomic_conversion_preserves_original(self):
        manifest = self.folder / "job.json"
        original = json_bytes(self.raw)
        manifest.write_bytes(original)
        live = existing(self.folder)
        self.assertEqual(revision(live, self.rev), self.result)
        self.assertEqual(manifest.read_bytes(), original)
        save(self.folder, live, status="completed")
        save(self.folder, live, status="completed")
        self.assertEqual((self.folder/"job.before-relative.json").read_bytes(), original)
        record = json.loads(manifest.read_bytes())
        self.assertEqual(record["files"], {"json":self.file.name})
        self.assertEqual(record["source"], self.raw["source"])
        self.assertEqual(existing(self.folder)["files"]["json"], str(self.file))

    def test_missing_damage_identity_and_unsafe_locations_are_distinct(self):
        digest = checksum(self.file)
        self.reason("missing", verified, self.folder/"missing", digest)
        self.reason("damaged", verified, self.file, "0"*64)
        with self.assertRaises(Problem) as err:
            verified_json(self.file, digest, job_id=str(uuid4()))
        self.assertEqual(err.exception.info["reason"], "identity")
        for name in ("../"+self.file.name, str(self.folder.parent/self.file.name),
                     str(self.old.parent/str(uuid4())/self.file.name)):
            self.reason("outside_job", paths, self.folder, self.raw | {"files":{"json":name}})
        self.reason("identity", paths, self.folder, self.raw | {"files":{"json":str(uuid4())+".json"}})

    def test_ambiguous_checkpoint_and_origins(self):
        check = dict(revision_id=self.rev, json=self.raw["files"]["json"], sha256="0"*64)
        self.reason("ambiguous", paths, self.folder, self.raw | {"checkpoints":{"align":check}})
        check.update(sha256=checksum(self.file), json=str(self.folder/self.file.name))
        self.reason("ambiguous", paths, self.folder, self.raw | {"checkpoints":{"align":check}})

    def test_shared_file_denied_before_io(self):
        external = self.folder.parent.parent/"outside"
        os.link(self.file, external)
        (self.folder/"job.json").write_bytes(json_bytes(self.raw))
        self.reason("outside_job", existing, self.folder)
        self.assertEqual(external.read_bytes(), json_bytes(self.result))

    def test_edited_or_missing_export_preserved(self):
        out = self.file.with_suffix(".md")
        files = {"md":str(out)}
        self.reason("missing", verify_exports, files, self.result)
        out.write_bytes(render(self.result["segments"],"md"))
        verify_exports(files,self.result)
        out.write_bytes(b"edited")
        self.reason("damaged", verify_exports, files, self.result)
        self.assertEqual(out.read_bytes(), b"edited")
