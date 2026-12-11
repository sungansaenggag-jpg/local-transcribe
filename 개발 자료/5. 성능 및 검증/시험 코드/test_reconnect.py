"""A slow file check must not replace a path already changed by a newer request."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jobs import read_json,save
from outputs import checksum,json_bytes
from runtime import Problem
from workspace_view import reconnect


class ReconnectRace(unittest.TestCase):
    def test_stale_path_after_hash_preserves_newer_choice(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            file=folder/"new.wav"
            file.write_bytes(b"same fixture bytes")
            state=dict(status="completed",source={"path":"old.wav","track":2},input_sha256=checksum(file))
            (folder/"job.json").write_bytes(json_bytes(state))
            def competing_choice(path):
                save(folder,state,source={"path":"already-reconnected.wav","track":2})
                return checksum(path)
            with patch("workspace_view.job_folder",return_value=folder), patch("workspace_view.inspect_audio",
                    return_value={"path":str(file),"track":2}), patch("workspace_view.checksum",side_effect=competing_choice):
                with self.assertRaises(Problem) as conflict:
                    reconnect(dict(job_id="test",input=str(file),expected_path="old.wav"))
            self.assertEqual(conflict.exception.info["code"],"REQUEST_CONFLICT")
            self.assertEqual(read_json(folder/"job.json")["source"]["path"],"already-reconnected.wav")
