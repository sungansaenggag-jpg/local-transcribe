from contextlib import contextmanager
import errno
import msvcrt
import time
from job_artifacts import job_entry


@contextmanager
def locked(path, wait=True):
    """Byte locks are released by Windows if the owning process exits."""
    with job_entry(path).open("a+b") as file:
        file.seek(0)
        while True:
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EDEADLK):
                    raise
                if not wait:
                    yield False
                    return
                time.sleep(0.05)
        try:
            yield True
        finally:
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
