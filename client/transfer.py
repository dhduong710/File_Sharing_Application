"""M0 public transfer interface; M2 supplies verified transfer implementations.

Folder orchestration belongs in folder.py; it is exposed through this service.
"""
from pathlib import Path
from threading import Event
from .connection import FspConnection
from .models import (DownloadResult, FolderTransferResult, Guard, Progress,
                     UploadIntent, UploadResult)


class TransferService:
    def __init__(self, conn: FspConnection):
        self.conn = conn

    def upload(self, local_path: Path, remote_path: str,
               progress: Progress, cancel: Event) -> UploadResult:
        raise NotImplementedError('M2: upload')

    def reconcile_upload(self, intent: UploadIntent) -> UploadResult:
        raise NotImplementedError('M2: reconcile uncertain commit using STAT')

    def download(self, remote_path: str, local_path: Path,
                 progress: Progress, cancel: Event,
                 guard: Guard | None = None) -> DownloadResult:
        raise NotImplementedError('M2: download')

    def upload_tree(self, local_root: Path, remote_root: str,
                    progress: Progress, cancel: Event,
                    retry: FolderTransferResult | None = None) -> FolderTransferResult:
        raise NotImplementedError('M2: folder upload')

    def download_tree(self, remote_root: str, local_root: Path,
                      progress: Progress, cancel: Event,
                      retry: FolderTransferResult | None = None) -> FolderTransferResult:
        raise NotImplementedError('M2: folder download')
