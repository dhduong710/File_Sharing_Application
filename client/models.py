"""Value types from Volume II §6.1; no network or GUI side effects."""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, TypedDict

Access = Literal['owner', 'read', 'read_write']
GrantAccess = Literal['none', 'read', 'read_write', 'inherit']


class Entry(TypedDict):
    id: int
    name: str
    path: str
    type: Literal['file', 'dir']
    size: int
    owner: str
    version: int
    access: Access


class SessionData(TypedDict):
    user_id: int
    username: str
    session_id: str
    cwd: str


class Guard(TypedDict):
    expected_id: int
    expected_version: int


@dataclass(frozen=True)
class Frame:
    kind: int
    payload: bytes


@dataclass(frozen=True)
class UploadResult:
    entry: Entry
    sha256: str
    reconciled: bool = False


@dataclass(frozen=True)
class UploadIntent:
    remote_path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class DownloadResult:
    local_path: Path
    size: int
    sha256: str


@dataclass(frozen=True)
class ManifestItem:
    relative_path: str
    type: Literal['file', 'dir']
    status: Literal['completed', 'skipped', 'failed']
    size: int
    sha256: str | None
    error_code: str | None


@dataclass(frozen=True)
class FolderTransferResult:
    direction: Literal['upload', 'download']
    local_root: Path
    remote_root: str
    items: tuple[ManifestItem, ...]
    interrupted: bool


Progress = Callable[[int, int, str], None]
