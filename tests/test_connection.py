"""Client rejects untrusted replies and enforces whole-frame deadlines."""
from contextlib import contextmanager
import socket
import threading
import time
import unittest
from unittest.mock import patch

from client.connection import FspConnection
from client.errors import FspError, ProtocolError, TransportError
from client import protocol
from support import receive


@contextmanager
def replying_peer(handler):
    listener=socket.socket()
    listener.bind(('127.0.0.1',0)); listener.listen(1); listener.settimeout(3)
    errors=[]
    def run():
        try:
            with listener.accept()[0] as sock:
                sock.settimeout(3); handler(sock)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as exc: errors.append(exc)
    thread=threading.Thread(target=run); thread.start()
    client=FspConnection()
    try:
        client.connect('127.0.0.1',listener.getsockname()[1])
        yield client
    finally:
        client.close(); thread.join(4); listener.close()
        if thread.is_alive(): raise AssertionError('Test reply peer hung')
        if errors: raise errors[0]


class ConnectionTests(unittest.TestCase):
    def test_local_argument_error_does_not_consume_id_or_close_socket(self):
        def handler(sock):
            message=protocol.decode_control(receive(sock).payload)
            self.assertEqual(message,{'rid':1,'op':'PING','args':{}})
            sock.sendall(protocol.encode_frame(protocol.encode_control({'rid':1,'status':'OK','data':{}})))
        with replying_peer(handler) as client:
            with self.assertRaises(ValueError): client.request('PING',{'unknown':1})
            self.assertTrue(client.connected); self.assertEqual(client.last_rid,0)
            self.assertEqual(client.request('PING',{}),{})

    def test_invalid_reply_closes_socket(self):
        replies=[{'rid':2,'status':'OK','data':{}},
                 {'rid':True,'status':'OK','data':{}},
                 {'rid':1,'status':'OK','data':{},'extra':1},
                 {'rid':1,'status':'OK','data':{'unexpected':1}}]
        for reply in replies:
            def handler(sock):
                receive(sock)
                sock.sendall(protocol.encode_frame(protocol.encode_control(reply)))
            with self.subTest(reply=reply),replying_peer(handler) as client:
                with self.assertRaises(ProtocolError): client.request('PING',{})
                self.assertFalse(client.connected)

    def test_recoverable_error_keeps_socket_and_increments_id(self):
        def handler(sock):
            first=protocol.decode_control(receive(sock).payload)
            self.assertEqual(first['rid'],1)
            sock.sendall(protocol.encode_frame(protocol.encode_control({'rid':1,'status':'ERROR','code':'SERVER_BUSY','message':'busy'})))
            second=protocol.decode_control(receive(sock).payload)
            self.assertEqual(second['rid'],2)
            sock.sendall(protocol.encode_frame(protocol.encode_control({'rid':2,'status':'OK','data':{}})))
        with replying_peer(handler) as client:
            with self.assertRaises(FspError): client.request('PING',{})
            self.assertTrue(client.connected)
            self.assertEqual(client.request('PING',{}),{})

    def test_slow_trickle_cannot_extend_absolute_frame_deadline(self):
        def handler(sock):
            receive(sock)
            raw=protocol.encode_frame(protocol.encode_control({'rid':1,'status':'OK','data':{}}))
            for byte in raw:
                sock.sendall(bytes([byte])); threading.Event().wait(.04)
        with patch.dict(protocol.CONSTANTS,{'frame_seconds':.15,'no_progress_seconds':.1}):
            with replying_peer(handler) as client:
                started=time.monotonic()
                with self.assertRaises(TransportError): client.request('PING',{})
                self.assertLess(time.monotonic()-started,1)
                self.assertFalse(client.connected)


if __name__=='__main__': unittest.main()
