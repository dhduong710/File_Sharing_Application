"""M0 controller interface shared by all GUI owners; M1 implements it."""
from threading import Event
from typing import Any, Callable
from .connection import FspConnection
from .transfer import TransferService
from .models import Progress, SessionData

Job = Callable[[FspConnection, TransferService, Progress, Event], Any]


class AppController:
    def __init__(self, root, host: str, port: int):
        raise NotImplementedError('M1: one worker, socket and Tk event queue')

    @property
    def host(self) -> str:
        raise NotImplementedError('M1')

    @property
    def port(self) -> int:
        raise NotImplementedError('M1')

    @property
    def session(self) -> SessionData | None:
        raise NotImplementedError('M1')

    def set_session(self, data: SessionData | None) -> None:
        raise NotImplementedError('M1')

    def submit(self, job: Job, on_success: Callable[[Any], None],
               on_error: Callable[[Exception], None],
               on_progress: Progress | None = None) -> int:
        raise NotImplementedError('M1')

    def cancel(self, job_id: int) -> None:
        raise NotImplementedError('M1')

    def is_busy(self) -> bool:
        raise NotImplementedError('M1')

    def disconnect(self) -> None:
        raise NotImplementedError('M1')

    def close(self) -> None:
        raise NotImplementedError('M1')
