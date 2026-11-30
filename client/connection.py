"""M0 interface. Socket/session implementation is an M1 deliverable."""
from .models import Frame


class FspConnection:
    def connect(self, host: str, port: int) -> None:
        raise NotImplementedError('M1: connection lifecycle')

    def request(self, op: str, args: dict) -> dict:
        raise NotImplementedError('M1: request/response state machine')

    def send_data(self, transfer_id: int, offset: int, data: bytes) -> None:
        raise NotImplementedError('M2: active upload')

    def recv_frame(self) -> Frame:
        raise NotImplementedError('M1: framed socket read')

    @property
    def last_rid(self) -> int:
        raise NotImplementedError('M1: request ID tracking')

    @property
    def connected(self) -> bool:
        raise NotImplementedError('M1: connection state')

    def close(self) -> None:
        raise NotImplementedError('M1: worker-owned cleanup')

    def interrupt(self) -> None:
        raise NotImplementedError('M1: thread-safe shutdown')
