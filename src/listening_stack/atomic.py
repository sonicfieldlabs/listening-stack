"""Stage private files next to the destination and publish with one rename."""

import os
import tempfile
from pathlib import Path


def publish(path: Path, data: bytes, *, check=None):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".staging-")
    staged = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if check:
            check(staged)
        os.replace(staged, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        staged.unlink(missing_ok=True)
