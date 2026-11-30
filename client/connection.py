"""Worker-owned persistent FSP/1 connection; interrupt only shuts down I/O."""
import select
import socket
import threading
import time

from . import protocol
from .errors import FspError, ProtocolError, TransportError
from .models import Frame

P = protocol.CONSTANTS


class FspConnection:
    def __init__(self):
        self._socket = None
        self._socket_lock = threading.Lock()
        self._owner = None
        self._rid = 0
        self._state = 'UNAUTHENTICATED'
        self._request_active = False

    def _check_owner(self):
        if self._owner is not None and self._owner != threading.get_ident():
            raise RuntimeError('Socket I/O belongs to its connection worker')

    def connect(self, host: str, port: int) -> None:
        self._check_owner()
        self.close()
        self._owner = threading.get_ident()
        try:
            # Assign socket before connect so controller cancellation can interrupt it.
            addresses = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            if not addresses:
                raise OSError('No IPv4 address')
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            with self._socket_lock:
                self._socket = sock
            sock.settimeout(P['no_progress_seconds'])
            sock.connect(addresses[0][4])
            sock.setblocking(False)
            self._rid = 0
            self._state = 'UNAUTHENTICATED'
        except OSError as exc:
            self.close()
            raise TransportError('Connection failed') from exc

    def _io(self, size: int, deadline: float, data: bytes | None = None,
            progress_timeout: bool = True) -> bytes:
        self._check_owner()
        sock = self._socket
        if sock is None:
            raise TransportError('Not connected')
        received = bytearray()
        done = 0
        progress_deadline = time.monotonic() + P['no_progress_seconds']
        while done < size:
            until = min(deadline, progress_deadline) if progress_timeout else deadline
            timeout = until - time.monotonic()
            if timeout <= 0:
                raise TransportError('Socket deadline exceeded')
            try:
                readable, writable, _ = select.select([sock] if data is None else [],
                                                     [sock] if data is not None else [], [], timeout)
                if not readable and not writable:
                    continue
                if data is None:
                    chunk = sock.recv(size - done)
                    if not chunk:
                        raise TransportError('Peer closed connection')
                    received.extend(chunk)
                    count = len(chunk)
                else:
                    count = sock.send(memoryview(data)[done:])
                    if count == 0:
                        raise TransportError('Socket write made no progress')
            except (BlockingIOError, InterruptedError):
                continue
            except (OSError, ValueError) as exc:
                raise TransportError('Socket I/O failed') from exc
            done += count
            progress_deadline = time.monotonic() + P['no_progress_seconds']
        return bytes(received)

    def _send_frame(self, frame: Frame) -> None:
        raw = protocol.encode_frame(frame)
        self._io(len(raw), time.monotonic() + P['frame_seconds'], raw)

    def request(self, op: str, args: dict) -> dict:
        self._check_owner()
        if not self.connected:
            raise TransportError('Not connected')
        if self._request_active:
            raise RuntimeError('Only one request may be in flight')
        if self._state == 'SENDING' or (self._state == 'RECEIVING' and op not in ('UPLOAD_COMMIT', 'TRANSFER_ABORT')):
            raise FspError('INVALID_STATE', 'Transfer already active')
        if self._rid == P['rid_max']:
            self.close()
            raise TransportError('Request IDs exhausted; reconnect')
        request = {'rid': self._rid + 1, 'op': op, 'args': args}
        # Local caller mistakes do not consume an ID or invalidate a healthy socket.
        try:
            protocol.validate_request(request, self._rid)
        except ProtocolError as exc:
            # A local API mistake is not a transport failure: keep the socket
            # and rid intact. ProtocolError is reserved for untrusted wire data.
            raise ValueError('Invalid request arguments') from exc
        self._rid += 1
        self._request_active = True
        try:
            self._send_frame(protocol.encode_control(request))
            frame = self.recv_frame()
            if frame.kind != P['control_kind']:
                raise ProtocolError('Expected a CONTROL response')
            response = protocol.decode_control(frame.payload)
            protocol.validate_response(response, op, self._rid)
            if response['status'] == 'ERROR':
                if op in ('UPLOAD_COMMIT', 'TRANSFER_ABORT'):
                    self._state = 'IDLE'
                raise FspError(response['code'], response['message'])
            if op == 'LOGIN': self._state = 'IDLE'
            elif op == 'UPLOAD_INIT': self._state = 'RECEIVING'
            elif op == 'DOWNLOAD_INIT': self._state = 'SENDING'
            elif op in ('UPLOAD_COMMIT', 'TRANSFER_ABORT'): self._state = 'IDLE'
            elif op == 'LOGOUT': self.close()
            return response['data']
        except TransportError:
            self.close()
            raise
        finally:
            self._request_active = False

    def send_data(self, transfer_id: int, offset: int, data: bytes) -> None:
        self._check_owner()
        if self._state != 'RECEIVING':
            raise FspError('INVALID_STATE', 'No active upload')
        try:
            frame = protocol.encode_data(transfer_id, offset, data)
        except ProtocolError as exc:
            raise ValueError('Invalid DATA arguments') from exc
        try: self._send_frame(frame)
        except TransportError:
            self.close()
            raise

    def recv_frame(self) -> Frame:
        self._check_owner()
        try:
            timeout = P['no_progress_seconds'] if self._state in ('SENDING', 'RECEIVING') else P['idle_seconds']
            first = self._io(1, time.monotonic() + timeout, progress_timeout=False)
            deadline = time.monotonic() + P['frame_seconds']
            header = first + self._io(protocol.HEADER.size - 1, deadline)
            kind, length = protocol.decode_header(header)
            frame = Frame(kind, self._io(length, deadline))
            if self._state == 'SENDING' and kind == P['control_kind']:
                protocol.validate_done(protocol.decode_control(frame.payload), self._rid)
                self._state = 'IDLE'
            return frame
        except TransportError:
            self.close()
            raise

    @property
    def last_rid(self) -> int:
        return self._rid

    @property
    def connected(self) -> bool:
        with self._socket_lock:
            return self._socket is not None

    def close(self) -> None:
        self._check_owner()
        with self._socket_lock:
            sock, self._socket = self._socket, None
            if sock is not None:
                sock.close()
        self._state = 'UNAUTHENTICATED'

    def interrupt(self) -> None:
        with self._socket_lock:
            if self._socket is not None:
                try: self._socket.shutdown(socket.SHUT_RDWR)
                except OSError: pass
