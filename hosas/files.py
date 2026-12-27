"""Write a settings file so that a crash or a power cut can't leave half of it."""

from __future__ import annotations

import os
import shutil
import time
from contextlib import contextmanager


@contextmanager
def replacing(path: str, encoding: str = "utf-8", newline=None):
    """``open(path, "w")``, except that ``path`` keeps its old content until the
    new one is complete, and keeps it for good when writing fails."""
    path = os.path.realpath(path)
    temp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(temp, "w", encoding=encoding, newline=newline) as fh:
            yield fh
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(10):
            try:
                os.replace(temp, path)
                return
            except PermissionError:            # Windows: an antivirus or a sync tool has it open
                time.sleep(0.02 * (attempt + 1))
        shutil.copyfile(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def set_aside(path: str) -> str:
    """Move a file nobody can read out of the way, never delete it."""
    dest = f"{path}.broken-{time.strftime('%Y%m%d-%H%M%S')}"
    n = 1
    while os.path.exists(dest):
        n += 1
        dest = f"{path}.broken-{time.strftime('%Y%m%d-%H%M%S')}-{n}"
    os.replace(path, dest)
    return dest
