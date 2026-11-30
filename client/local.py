"""Linux directory-descriptor operations: never follow local symlinks."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat

from .errors import CancelledError, LocalFileError
from .protocol import CONSTANTS as P


def checked(cancel):
    if cancel.is_set():
        raise CancelledError('Transfer cancelled; reconnect before retry')


@contextmanager
def directory(path: Path):
    path = Path(os.path.abspath(path))
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in path.parts[1:]:
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


@contextmanager
def source(path: Path):
    with directory(path.parent) as parent:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise LocalFileError('Source must be a regular file')
            if info.st_size > P['file_max']:
                raise LocalFileError('File exceeds 2 GiB limit')
            yield fd, info
        finally:
            os.close(fd)


def fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def digest_fd(fd, cancel):
    digest = hashlib.sha256()
    size = 0
    while True:
        checked(cancel)
        chunk = os.read(fd, P['chunk_max'])
        if not chunk: break
        digest.update(chunk)
        size += len(chunk)
        if size > P['file_max']: raise LocalFileError('Source grew beyond file limit')
    return size, digest.hexdigest()


def hash_file(path, cancel):
    try:
        with source(Path(path)) as (fd, before):
            size, digest = digest_fd(fd, cancel)
            if size != before.st_size or fingerprint(before) != fingerprint(os.fstat(fd)):
                raise LocalFileError('Source changed while hashing')
            return size, digest
    except OSError as exc:
        raise LocalFileError(str(exc)) from exc


def write_all(fd, chunk):
    view = memoryview(chunk)
    while view:
        n = os.write(fd, view)
        if not n: raise OSError('Local write made no progress')
        view = view[n:]
