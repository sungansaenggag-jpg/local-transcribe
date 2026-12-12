"""Dispatch a Windows file drop from the native event loop in an isolated process."""
from pathlib import Path
import queue
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == "win32", "Windows desktop required")
class FileDropTests(unittest.TestCase):
    def test_drop_during_mainloop(self):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "faulthandler", __file__, "--drop"],
            capture_output=True, timeout=25,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))


def dispatch_drop():
    import tkinter as tk

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "완성품/프로그램"))
    from verify_desktop import drop
    from windows_drop import enable_drop

    path = Path(__file__).parent / "공개 시험 [01] & A.m4a"
    root = tk.Tk()
    root.update_idletasks()
    pending = queue.SimpleQueue()
    close = enable_drop(root, pending.put)

    def consume():
        if pending.empty():
            root.after(10, consume)
        else:
            root.quit()

    root.after(1, lambda: drop(root, path, post=True))
    root.after(10, consume)
    root.after(5000, root.quit)
    try:
        root.mainloop()
        assert pending.get_nowait() == [str(path)]
    finally:
        close()
        root.destroy()


if __name__ == "__main__":
    if sys.argv[1:] == ["--drop"]:
        dispatch_drop()
    else:
        unittest.main()
