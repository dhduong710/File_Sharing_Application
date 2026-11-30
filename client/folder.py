"""Sequential folder transfers and durable, credential-free retry manifests."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import stat

from . import local
from .errors import FspError, LocalFileError, TransportError, UncertainUploadError
from .models import FolderTransferResult, ManifestItem
from .protocol import CONSTANTS as P


def relative_name(value, failed=False):
    if not isinstance(value, str): raise LocalFileError('Invalid manifest path type')
    if value == '.': return value
    parts = value.split('/')
    if not value or value.startswith('/') or any(p in ('', '.', '..') for p in parts):
        raise LocalFileError('Unsafe manifest relative path')
    # Failed incompatible names are preserved losslessly for reporting. They
    # still pass traversal checks and are revalidated before every retry/I/O.
    try:
        sizes = [len(part.encode('utf-8')) for part in parts]
        length = len(value.encode('utf-8'))
    except UnicodeEncodeError as exc:
        if not failed: raise LocalFileError('Local filename is not valid UTF-8') from exc
        sizes = [len(part.encode('utf-8', 'surrogatepass')) for part in parts]
        length = len(value.encode('utf-8', 'surrogatepass'))
    for part, size in zip(parts, sizes):
        if size > P['name_max_bytes'] or (not failed and
                ('\\' in part or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in part))):
            raise LocalFileError('Incompatible local filename')
    if len(parts) > P['depth_max'] or length > P['path_max_bytes']:
        raise LocalFileError('Manifest path exceeds limits')
    return value


def manifest_path(result):
    key = '\0'.join((result.direction, str(result.local_root), result.remote_root))
    suffix = hashlib.sha256(key.encode()).hexdigest()[:24]
    return result.local_root.parent / ('.fsp-manifest-' + suffix + '.json')


def save_manifest(result, exclusive=False):
    path = manifest_path(result)
    data = asdict(result)
    data['local_root'] = str(result.local_root)
    raw = json.dumps(data, ensure_ascii=True, indent=2).encode('utf-8')
    with local.directory(path.parent) as parent:
        temp = '.fsp-manifest-' + secrets.token_hex(16) + '.part'
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        try:
            local.write_all(fd, raw)
            os.fsync(fd)
            if exclusive:
                os.link(temp, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            else:
                os.replace(temp, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            os.close(fd)
            try: os.unlink(temp, dir_fd=parent)
            except FileNotFoundError: pass
    return path


def load_manifest(path):
    with local.source(Path(path)) as (fd, info):
        if info.st_size > 16 * 1024 * 1024: raise LocalFileError('Manifest too large')
        chunks = bytearray()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk: break
            chunks.extend(chunk)
    try:
        data = json.loads(chunks)
        if set(data) != {'direction', 'local_root', 'remote_root', 'interrupted', 'items'}:
            raise ValueError('Unexpected manifest fields')
        if data['direction'] not in ('upload', 'download') or type(data['interrupted']) is not bool:
            raise ValueError('Invalid manifest metadata')
        items = tuple(ManifestItem(**item) for item in data['items'])
        result = FolderTransferResult(data['direction'], Path(data['local_root']), data['remote_root'], items, data['interrupted'])
        validate_retry(result)
        return result
    except (ValueError, TypeError, KeyError) as exc:
        raise LocalFileError('Invalid manifest') from exc


def validate_retry(result):
    if not result.local_root.is_absolute() or not isinstance(result.remote_root, str) or len(result.items) > P['tree_nodes_max']:
        raise LocalFileError('Invalid manifest roots or limits')
    seen = set()
    for item in result.items:
        relative_name(item.relative_path, failed=item.status=='failed')
        if item.relative_path in seen or item.type not in ('file', 'dir') or item.status not in ('completed', 'skipped', 'failed'):
            raise LocalFileError('Invalid manifest item')
        if type(item.size) is not int or not 0 <= item.size <= P['file_max']:
            raise LocalFileError('Invalid manifest size')
        if item.sha256 is not None and (len(item.sha256) != 64 or any(c not in '0123456789abcdef' for c in item.sha256)):
            raise LocalFileError('Invalid manifest hash')
        seen.add(item.relative_path)


def transfer_tree(service, direction, local_root, remote_root, progress, cancel, retry):
    local_root = Path(os.path.abspath(local_root))
    remote_root = remote_root.rstrip('/') or '/'
    previous = {}
    if retry is not None:
        validate_retry(retry)
        if (retry.direction, retry.local_root, retry.remote_root) != (direction, local_root, remote_root):
            raise LocalFileError('Retry requires the same direction and roots')
        previous = {i.relative_path: i for i in retry.items}
    items, pending = [], [('.', 'dir', None)]
    total = done = discovered = 0
    interrupted = False
    seen_ids = set()

    def snapshot():
        current = {i.relative_path for i in items}
        unfinished = interrupted or bool(pending)
        remaining = tuple(i for name, i in previous.items() if name not in current) if unfinished else ()
        return FolderTransferResult(direction, local_root, remote_root, tuple(items) + remaining, unfinished)

    def remote(rel):
        return remote_root if rel == '.' else remote_root.rstrip('/') + '/' + rel

    def report(n, _size, path): progress(done+n, total, path)

    try:
        save_manifest(FolderTransferResult(direction, local_root, remote_root, retry.items if retry else tuple(), True), exclusive=retry is None)
    except OSError as exc:
        raise LocalFileError('Cannot create folder manifest; load the existing manifest to retry, or choose new roots: ' + str(exc)) from exc

    while pending:
        rel, kind, entry = pending.pop()
        target = local_root if rel == '.' else local_root.joinpath(*PurePosixPath(rel).parts)
        size, digest, status = 0, None, 'completed'
        children = []
        try:
            local.checked(cancel)
            relative_name(rel)
            if len(items) >= P['tree_nodes_max']:
                raise FspError('LIMIT_EXCEEDED', 'Tree node limit exceeded')
            if direction == 'upload':
                if kind == 'dir':
                    with local.directory(target) as fd:
                        try: service.conn.request('MKDIR', {'path': remote(rel)})
                        except FspError as exc:
                            if exc.code != 'ALREADY_EXISTS' or rel not in previous: raise
                            existing = service.conn.request('STAT', {'path': remote(rel)})['entry']
                            if existing['type'] != 'dir': raise FspError('ALREADY_EXISTS', 'Expected directory')
                            status = 'skipped'
                        with os.scandir(fd) as scan:
                            for item in scan:
                                name = item.name
                                child = name if rel == '.' else rel + '/' + name
                                info = item.stat(follow_symlinks=False)
                                children.append((child, 'dir' if stat.S_ISDIR(info.st_mode) else 'file', None))
                                if discovered + len(children) + 1 > P['tree_nodes_max']:
                                    raise FspError('LIMIT_EXCEEDED', 'Tree node limit exceeded')
                        children.sort(key=lambda item: item[0])
                else:
                    size, digest = local.hash_file(target, cancel)
                    total += size
                    if total > P['tree_bytes_max']: raise FspError('LIMIT_EXCEEDED', 'Tree byte limit exceeded')
                    skip = False
                    if rel in previous:
                        try:
                            existing = service.conn.request('STAT', {'path': remote(rel)})
                        except FspError as exc:
                            if exc.code != 'NOT_FOUND': raise
                        else:
                            if existing['entry']['type'] != 'file' or existing['entry']['size'] != size or existing['sha256'] != digest:
                                raise FspError('ALREADY_EXISTS', 'Retry target differs from source')
                            skip = True
                    if skip: status = 'skipped'
                    else: service.upload(target, remote(rel), report, cancel)
                    done += size
            elif kind == 'dir':
                with local.directory(target.parent) as parent:
                    try: os.mkdir(target.name, 0o700, dir_fd=parent)
                    except FileExistsError:
                        if rel not in previous: raise LocalFileError('Destination directory already exists')
                        status = 'skipped'
                with local.directory(target): pass
                current = service.conn.request('STAT', dict(path=remote(rel), **({'expected_id': entry['id'], 'expected_version': entry['version']} if entry else {})))['entry']
                if current['type'] != 'dir' or current['id'] == 0:
                    raise FspError('INVALID_PATH', 'Choose a real remote directory or shared alias')
                seen_ids.add(current['id'])
                cursor = 0
                while True:
                    page = service.conn.request('LIST', dict(path=remote(rel), cursor=cursor, limit=P['page_max']))
                    for child in page['entries']:
                        if child['id'] == 0 or child['id'] in seen_ids: continue
                        seen_ids.add(child['id'])
                        child_rel = child['name'] if rel == '.' else rel + '/' + child['name']
                        relative_name(child_rel)
                        children.append((child_rel, child['type'], child))
                    if page['next_cursor'] is None: break
                    cursor = page['next_cursor']
                    if len(children) > P['tree_nodes_max']: raise FspError('LIMIT_EXCEEDED', 'Tree node limit exceeded')
            else:
                current = service.conn.request('STAT', dict(path=remote(rel), expected_id=entry['id'], expected_version=entry['version']))
                size, digest = current['entry']['size'], current['sha256']
                total += size
                if total > P['tree_bytes_max']: raise FspError('LIMIT_EXCEEDED', 'Tree byte limit exceeded')
                skip = False
                if rel in previous:
                    try:
                        with local.directory(target.parent) as parent: os.stat(target.name, dir_fd=parent, follow_symlinks=False)
                    except FileNotFoundError: pass
                    else:
                        if local.hash_file(target, cancel) != (size, digest): raise LocalFileError('Retry target differs from remote content')
                        skip = True
                if skip: status = 'skipped'
                else: service.download(remote(rel), target, report, cancel, {'expected_id':entry['id'], 'expected_version':entry['version']})
                done += size
            discovered += len(children)
            if discovered + 1 > P['tree_nodes_max']:
                raise FspError('LIMIT_EXCEEDED', 'Tree node limit exceeded')
            pending.extend(reversed(children))
            items.append(ManifestItem(rel, kind, status, size, digest, None))
        except (FspError, TransportError, LocalFileError, OSError, ValueError) as exc:
            if isinstance(exc, UncertainUploadError): size, digest = exc.intent.size, exc.intent.sha256
            code = exc.code if isinstance(exc, FspError) else type(exc).__name__
            items.append(ManifestItem(rel, kind, 'failed', size, digest, code))
            if isinstance(exc, TransportError) or cancel.is_set() or not service.conn.connected or code == 'LIMIT_EXCEEDED':
                interrupted = True
                service.conn.close()
        # Save after every item, even if the connection has gone away.
        try: save_manifest(snapshot())
        except OSError as exc: raise LocalFileError('Cannot persist folder manifest: ' + str(exc)) from exc
        if interrupted: break
    return snapshot()
