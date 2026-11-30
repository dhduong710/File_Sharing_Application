"""Verified streaming transfers, bounded to a single 64 KiB DATA chunk."""
import hashlib
import os
from pathlib import Path
import secrets
from threading import Event

from .connection import FspConnection
from . import local, protocol
from .errors import (FspError, ProtocolError, TransportError, UncertainUploadError,
                     CancelledError, LocalFileError)
from .models import (DownloadResult, FolderTransferResult, Guard, Progress,
                     UploadIntent, UploadResult)

P = protocol.CONSTANTS


class TransferService:
    def __init__(self, conn: FspConnection):
        self.conn = conn

    def upload(self, local_path: Path, remote_path: str,
               progress: Progress, cancel: Event) -> UploadResult:
        active = None
        committing = False
        intent = None
        try:
            with local.source(Path(local_path)) as (fd, before):
                size, digest = local.digest_fd(fd, cancel)
                if size != before.st_size or local.fingerprint(before) != local.fingerprint(os.fstat(fd)):
                    raise LocalFileError('Source changed while hashing')
                intent = UploadIntent(remote_path, size, digest)
                local.checked(cancel)
                ready = self.conn.request('UPLOAD_INIT', dict(path=remote_path, size=size, sha256=digest))
                active = ready['transfer_id']
                os.lseek(fd, 0, os.SEEK_SET)
                offset, streamed = 0, hashlib.sha256()
                while offset < size:
                    local.checked(cancel)
                    chunk = os.read(fd, min(P['chunk_max'], size-offset))
                    if not chunk: raise LocalFileError('Source truncated while uploading')
                    streamed.update(chunk)
                    self.conn.send_data(active, offset, chunk)
                    offset += len(chunk)
                    progress(offset, size, remote_path)
                if (local.fingerprint(before) != local.fingerprint(os.fstat(fd)) or
                        streamed.hexdigest() != digest):
                    raise LocalFileError('Source changed while uploading')
                local.checked(cancel)
                committing = True
                result = self.conn.request('UPLOAD_COMMIT', dict(transfer_id=active))
                active = None
                if result['sha256'] != digest or result['entry']['size'] != size or result['entry']['type'] != 'file':
                    raise ProtocolError('Commit does not match uploaded content')
                return UploadResult(result['entry'], digest)
        except TransportError as exc:
            self.conn.close()
            if committing:
                raise UncertainUploadError(intent, 'Commit reply unavailable; reconnect and reconcile using STAT') from exc
            raise
        except Exception as exc:
            if active is not None and self.conn.connected and not committing:
                try: self.conn.request('TRANSFER_ABORT', dict(transfer_id=active))
                except Exception: pass
                self.conn.close()
            if isinstance(exc, OSError): raise LocalFileError(str(exc)) from exc
            raise
        finally:
            # Cancellation always invalidates the socket, including before INIT.
            if cancel.is_set(): self.conn.close()

    def reconcile_upload(self, intent: UploadIntent) -> UploadResult:
        result = self.conn.request('STAT', dict(path=intent.remote_path))
        entry = result['entry']
        if entry['type'] != 'file' or entry['size'] != intent.size or result['sha256'] != intent.sha256:
            raise FspError('ALREADY_EXISTS', 'Destination contains different content')
        return UploadResult(entry, result['sha256'], reconciled=True)

    def download(self, remote_path: str, local_path: Path,
                 progress: Progress, cancel: Event,
                 guard: Guard | None = None) -> DownloadResult:
        target = Path(local_path)
        started = False
        try:
            local.checked(cancel)
            with local.directory(target.parent) as parent:
                try:
                    os.stat(target.name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError: pass
                else: raise LocalFileError('Destination already exists')
                temp = '.fsp-' + secrets.token_hex(16) + '.part'
                fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent)
                published = False
                try:
                    ready = self.conn.request('DOWNLOAD_INIT', dict(path=remote_path, **(guard or {})))
                    started = True
                    size, transfer_id = ready['size'], ready['transfer_id']
                    if size > P['file_max']: raise ProtocolError('File exceeds transfer limit')
                    digest, offset = hashlib.sha256(), 0
                    while True:
                        local.checked(cancel)
                        frame = self.conn.recv_frame()
                        if frame.kind == P['control_kind']:
                            event = protocol.decode_control(frame.payload)
                            protocol.validate_done(event, self.conn.last_rid)
                            done = event['data']
                            if (done['transfer_id'] != transfer_id or done['size'] != size or
                                    done['sha256'] != ready['sha256'] or offset != size or
                                    digest.hexdigest() != ready['sha256']):
                                raise ProtocolError('Download size/hash/DONE mismatch')
                            break
                        tid, chunk_offset, chunk = protocol.decode_data(frame)
                        if tid != transfer_id or chunk_offset != offset or len(chunk) > size-offset:
                            raise ProtocolError('Download DATA sequence mismatch')
                        local.write_all(fd, chunk)
                        digest.update(chunk)
                        offset += len(chunk)
                        progress(offset, size, remote_path)
                    local.checked(cancel)
                    os.fsync(fd)
                    os.close(fd)
                    fd = -1
                    # Hard-link publication is atomic and cannot replace a destination.
                    os.link(temp, target.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                    published = True
                    os.fsync(parent)
                    return DownloadResult(target, size, digest.hexdigest())
                except Exception:
                    if published: os.unlink(target.name, dir_fd=parent)
                    raise
                finally:
                    if fd >= 0: os.close(fd)
                    os.unlink(temp, dir_fd=parent)
        except TransportError:
            self.conn.close()
            raise
        except OSError as exc:
            if started: self.conn.close()
            raise LocalFileError(str(exc)) from exc
        except Exception:
            if started: self.conn.close()
            raise
        finally:
            if cancel.is_set(): self.conn.close()

    def upload_tree(self, local_root: Path, remote_root: str,
                    progress: Progress, cancel: Event,
                    retry: FolderTransferResult | None = None) -> FolderTransferResult:
        from .folder import transfer_tree
        return transfer_tree(self, 'upload', Path(local_root), remote_root, progress, cancel, retry)

    def download_tree(self, remote_root: str, local_root: Path,
                      progress: Progress, cancel: Event,
                      retry: FolderTransferResult | None = None) -> FolderTransferResult:
        from .folder import transfer_tree
        return transfer_tree(self, 'download', Path(local_root), remote_root, progress, cancel, retry)
