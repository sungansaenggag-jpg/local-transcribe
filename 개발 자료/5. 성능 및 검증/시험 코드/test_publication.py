import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import tempfile
import threading
import unittest

from outputs import publish


class PublicationTests(unittest.TestCase):
    def test_transient_reader_does_not_interrupt_manifest_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"job.json"
            path.write_bytes(b"old")
            api=C.windll.kernel32
            api.CreateFileW.restype=W.HANDLE
            api.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE]
            handle=api.CreateFileW(str(path),0x80000000,1,None,3,0,None)
            self.assertNotEqual(handle,W.HANDLE(-1).value)
            release=threading.Timer(.1,api.CloseHandle,args=(W.HANDLE(handle),))
            release.start()
            try:
                publish(path,b"new",replace=True)
            finally:
                release.join()
            self.assertEqual(path.read_bytes(),b"new")
