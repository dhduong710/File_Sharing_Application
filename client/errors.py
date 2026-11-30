"""Stable error interface shared by client services and GUI panels."""
from .models import UploadIntent


class FspError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f'{code}: {message}')


class TransportError(Exception):
    pass


class ProtocolError(TransportError):
    pass


class UncertainUploadError(TransportError):
    def __init__(self, intent: UploadIntent, message: str):
        self.intent = intent
        super().__init__(message)


class CancelledError(TransportError):
    pass


class LocalFileError(Exception):
    pass
