"""M0 byte-level checks over real socketpairs; no business-handler claims."""
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import subprocess
import unittest

from client import protocol as wire
from client.errors import ProtocolError
from client.models import Frame

ROOT=Path(__file__).resolve().parents[1]
PEER=ROOT/'build/contract_peer'
FIXTURES=json.loads((ROOT/'shared/fixtures/frames.json').read_text())


def exact(sock,n):
    result=bytearray()
    while len(result)<n:
        part=sock.recv(n-len(result))
        if not part: raise EOFError('Incomplete test response')
        result.extend(part)
    return bytes(result)


def receive(sock):
    header=exact(sock,12)
    _,length=wire.decode_header(header)
    return wire.decode_frame(header+exact(sock,length))


@contextmanager
def peer(mode='echo'):
    parent,child=socket.socketpair()
    parent.settimeout(3)
    process=subprocess.Popen([str(PEER),mode,str(child.fileno())],pass_fds=(child.fileno(),),
                             stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    child.close()
    try: yield parent,process
    finally:
        parent.close()
        try: process.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill(); process.communicate()
            raise AssertionError('Contract peer hung')


class FramingTests(unittest.TestCase):
    def test_python_matches_document_golden_bytes(self):
        self.assertEqual(wire.encode_frame(wire.encode_control({'rid':7,'op':'PWD','args':{}})).hex(),FIXTURES['control_pwd_hex'])
        self.assertEqual(wire.encode_frame(wire.encode_data(123,0,b'ABC')).hex(),FIXTURES['data_abc_hex'])

    def test_c_encoder_matches_document_and_python(self):
        with peer('golden') as (sock,process):
            for key in ('control_pwd_hex','data_abc_hex'):
                golden=bytes.fromhex(FIXTURES[key])
                self.assertEqual(exact(sock,len(golden)),golden)
            self.assertEqual(process.wait(timeout=3),0)

    def test_c_decodes_then_encodes_fragmented_and_coalesced_frames(self):
        control=bytes.fromhex(FIXTURES['control_pwd_hex'])
        data=bytes.fromhex(FIXTURES['data_abc_hex'])
        with peer() as (sock,process):
            for chunk in (control[:1],control[1:3],control[3:12],control[12:]): sock.sendall(chunk)
            self.assertEqual(exact(sock,len(control)),control)
            sock.sendall(control+data+control)
            self.assertEqual(exact(sock,len(control)*2+len(data)),control+data+control)
            sock.shutdown(socket.SHUT_WR)
            self.assertEqual(process.wait(timeout=3),0)

    def test_c_and_python_accept_boundary_payload_sizes(self):
        for kind,sizes in [(1,(1,1048576)),(2,(17,65552))]:
            for length in sizes:
                frame=Frame(kind,b'x'*length)
                raw=wire.encode_frame(frame)
                with self.subTest(kind=kind,length=length),peer() as (sock,process):
                    sock.sendall(raw)
                    self.assertEqual(receive(sock),frame)
                    sock.shutdown(socket.SHUT_WR)
                    self.assertEqual(process.wait(timeout=3),0)

    def test_c_and_python_reject_bad_headers_without_waiting_for_payload(self):
        base=bytes.fromhex(FIXTURES['control_pwd_hex'])[:12]
        bad=[b'FAIL'+base[4:],base[:4]+b'\x02'+base[5:],base[:5]+b'\x03'+base[6:],
             base[:6]+b'\x00\x01'+base[8:]]
        for kind,length in ((1,0),(1,1048577),(2,16),(2,65553),(2,0)):
            bad.append(wire.HEADER.pack(b'FSH1',1,kind,0,length))
        for header in bad:
            with self.subTest(header=header.hex()):
                with self.assertRaises(ProtocolError): wire.decode_header(header)
                with peer() as (sock,process):
                    sock.sendall(header)
                    self.assertEqual(sock.recv(1),b'')
                    self.assertEqual(process.wait(timeout=3),1)

    def test_partial_header_or_payload_never_yields_frame(self):
        raw=bytes.fromhex(FIXTURES['control_pwd_hex'])
        for cut in (1,3,11,12,20,len(raw)-1):
            with self.subTest(cut=cut),peer() as (sock,process):
                sock.sendall(raw[:cut]); sock.shutdown(socket.SHUT_WR)
                self.assertEqual(sock.recv(1),b'')
                process.wait(timeout=3)

    def test_absolute_read_deadline(self):
        with peer('timeout') as (_,process): self.assertEqual(process.wait(timeout=3),0)

    def test_mock_ping_and_unsupported_command_rejection(self):
        with peer('ping') as (sock,process):
            for rid,op in [(1,'PING'),(2,'LOGIN')]:
                sock.sendall(wire.encode_frame(wire.encode_control({'rid':rid,'op':op,'args':{}})))
                reply=wire.decode_control(receive(sock).payload)
                wire.validate_response(reply,op,rid)
                if op=='PING': self.assertEqual(reply,{'rid':1,'status':'OK','data':{}})
                else: self.assertEqual(reply['code'],'UNKNOWN_OP')
            sock.shutdown(socket.SHUT_WR)
            self.assertEqual(process.wait(timeout=3),0)
        subprocess.run([str(PEER),'check-mocks'],check=True)

    def test_data_subheader_is_uint64_big_endian(self):
        for tid,offset in ((123,0),(2**53-1,2**32+7),(2**64-1,2**64-1)):
            frame=wire.encode_data(tid,offset,b'X')
            self.assertEqual(wire.decode_data(frame),(tid,offset,b'X'))
            self.assertEqual(frame.payload[:8],tid.to_bytes(8,'big'))
        for tid,offset,data in ((0,0,b'X'),(1,-1,b'X'),(1,0,b''),(1,0,b'X'*65537)):
            with self.subTest(tid=tid,offset=offset),self.assertRaises(ProtocolError): wire.encode_data(tid,offset,data)


if __name__=='__main__': unittest.main()
