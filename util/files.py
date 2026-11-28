'''Collection of utility functions related to files.'''

import os
import tempfile

from pathlib import Path


def write_atomically(path: Path | str, content: bytes) -> None:
    '''Writes `content` to `path` so that nobody can ever read a half written file.

    The data first goes into a temporary file next to the target, which then replaces the target in one step. This matters
    for the cover cache: several requests (Discord messages, the web UI) may ask for the same cover at the same moment, and a
    reader that only sees the first part of an image would send a broken picture. '''

    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)

    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def is_usable(path: Path | str) -> bool:
    '''True if `path` is a file that is not empty (an empty file left behind by an earlier failure is not a cover).'''

    try:
        return Path(path).stat().st_size > 0
    except OSError:
        return False
