"""Reproducible M2 demo against a real server; no test mocks or seeded database."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import socket
import time
import tempfile
import threading

from client import protocol
from client.connection import FspConnection
from client.errors import FspError
from client.transfer import TransferService
from client.models import UploadIntent


def expect(code, fn):
    try: fn()
    except FspError as exc:
        if exc.code == code: return
        raise
    raise AssertionError('Expected ' + code)


def framing_demo(host, port):
    first=protocol.encode_frame(protocol.encode_control(dict(rid=1,op='PING',args={})))
    second=protocol.encode_frame(protocol.encode_control(dict(rid=2,op='PING',args={})))
    with socket.create_connection((host,port),timeout=5) as sock:
        for piece in (first[:1],first[1:3],first[3:12],first[12:]+second): sock.sendall(piece)
        def exact(n):
            result=bytearray()
            while len(result)<n:
                data=sock.recv(n-len(result))
                if not data: raise RuntimeError('Incomplete real-server response')
                result.extend(data)
            return bytes(result)
        for rid in (1,2):
            kind,length=protocol.decode_header(exact(protocol.HEADER.size))
            assert kind==protocol.CONSTANTS['control_kind']
            response=protocol.decode_control(exact(length))
            protocol.validate_response(response,'PING',rid)
            assert response['status']=='OK'


def run(host, port, size_mib, checkpoint=False):
    connections=[]
    cancel=threading.Event()
    progress=lambda *args:None
    try:
        if checkpoint: framing_demo(host,port)
        def account(prefix):
            conn=FspConnection(); connections.append(conn); conn.connect(host,port)
            username=prefix+'_'+secrets.token_hex(5); password=secrets.token_urlsafe(24)
            conn.request('REGISTER',dict(username=username,password=password))
            conn.request('LOGIN',dict(username=username,password=password))
            return conn,username,password
        alice,alice_name,alice_pw=account('alice'); bob,bob_name,_=account('bob')
        if checkpoint:
            third=FspConnection(); connections.append(third); third.connect(host,port)
            expect('ALREADY_LOGGED_IN',lambda:third.request('LOGIN',dict(username=alice_name,password=alice_pw)))
            third.close()
            assert alice.request('PWD',{})['cwd']=='/'
        upload,download=TransferService(alice),TransferService(bob)
        with tempfile.TemporaryDirectory(prefix='fsp-m2-demo-') as temp:
            root=Path(temp); source=root/'payload.bin'; digest=hashlib.sha256()
            chunk=bytes(range(256))*256
            with source.open('wb') as f:
                for _ in range(size_mib*16): f.write(chunk); digest.update(chunk)
            folder=alice.request('MKDIR',dict(path='/demo'))['entry']
            result=upload.upload(source,'/demo/payload.bin',progress,cancel)
            assert result.sha256 == digest.hexdigest()
            alias=f'/shared/{alice_name}/{folder["id"]}'
            expect('NOT_FOUND',lambda:bob.request('STAT',dict(path=alias)))
            alice.request('ACL_SET',dict(path='/demo',user=bob_name,access='read'))
            found=bob.request('SEARCH',dict(query='PAYLOAD',base_path='/'))['entries']
            assert len(found)==1
            saved=download.download(found[0]['path'],root/'received.bin',progress,cancel,
                dict(expected_id=found[0]['id'],expected_version=found[0]['version']))
            assert saved.sha256 == digest.hexdigest() and saved.size==size_mib*1024*1024
            expect('ACCESS_DENIED',lambda:bob.request('MKDIR',dict(path=alias+'/denied')))
            if checkpoint:
                ready=alice.request('UPLOAD_INIT',dict(path='/demo/interrupted.bin',size=saved.size,sha256=saved.sha256))
                alice.send_data(ready['transfer_id'],0,chunk)
                bob.request('LIST',dict(path='/'))
                alice.close(); alice.connect(host,port)
                until=time.monotonic()+5
                while True:
                    try: alice.request('LOGIN',dict(username=alice_name,password=alice_pw)); break
                    except FspError as exc:
                        if exc.code!='ALREADY_LOGGED_IN' or time.monotonic()>until: raise
                        time.sleep(.02)
                expect('NOT_FOUND',lambda:alice.request('STAT',dict(path='/demo/interrupted.bin')))
                retried=upload.upload(source,'/demo/interrupted.bin',progress,cancel)
                assert retried.sha256==saved.sha256
                assert upload.reconcile_upload(UploadIntent('/demo/interrupted.bin',saved.size,saved.sha256)).reconciled
            alice.request('ACL_SET',dict(path='/demo',user=bob_name,access='read_write'))
            bob.request('MKDIR',dict(path=alias+'/from_bob'))
            ready=bob.request('UPLOAD_INIT',dict(path=alias+'/reserved',size=0,sha256=hashlib.sha256(b'').hexdigest()))
            expect('TRANSFER_CONFLICT',lambda:alice.request('DELETE',dict(path='/demo',recursive=True)))
            bob.request('TRANSFER_ABORT',dict(transfer_id=ready['transfer_id']))
            tree=root/'tree'; (tree/'nested'/'empty').mkdir(parents=True)
            (tree/'zero').touch(); (tree/'nested'/'hello.txt').write_text('Xin chào\n',encoding='utf-8')
            sent=upload.upload_tree(tree,'/tree',progress,cancel)
            assert not sent.interrupted and all(i.status=='completed' for i in sent.items)
            received=upload.download_tree('/tree',root/'tree-copy',progress,cancel)
            assert not received.interrupted and all(i.status=='completed' for i in received.items)
            assert (root/'tree-copy'/'nested'/'empty').is_dir()
            alice.request('COPY',dict(src='/tree',dst='/copy'))
            alice.request('RENAME',dict(src='/copy',dst='/renamed'))
            alice.request('MOVE',dict(src='/renamed',dst='/demo/moved'))
            bob.request('COPY',dict(src=alias+'/payload.bin',dst='/my-copy.bin'))
            alice.request('ACL_SET',dict(path='/demo',user=bob_name,access='none'))
            expect('NOT_FOUND',lambda:bob.request('STAT',dict(path=alias)))
            assert bob.request('STAT',dict(path='/my-copy.bin'))['sha256']==digest.hexdigest()
            logs=alice.request('LOG_LIST',dict(limit=200))['entries']
            assert any(e['op']=='UPLOAD' and e['outcome']=='ok' for e in logs)
            assert any(e['op']=='DOWNLOAD' and e['outcome']=='sent' for e in logs)
            alice.request('DELETE',dict(path='/demo',recursive=True))
            alice.request('DELETE',dict(path='/tree',recursive=True))
            bob.request('DELETE',dict(path='/my-copy.bin',recursive=False))
            summary=dict(result='M2 DEMO PASS',bytes=saved.size,sha256=saved.sha256,
                         folder_items=len(sent.items),real_clients=2)
            if checkpoint:
                summary.update(result='CHECKPOINT 2 DEMO PASS',fragmented_and_coalesced_frames=True,duplicate_login_rejected=True,interrupted_upload_retried_from_zero=True,stat_reconciliation=True)
        alice.request('LOGOUT',{}); bob.request('LOGOUT',{})
        return summary
    finally:
        for conn in connections: conn.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=9090)
    parser.add_argument('--size-mib',type=int,default=100)
    args=parser.parse_args()
    if not 1<=args.size_mib<=2048: parser.error('size-mib must be 1–2048')
    if not 1<=args.port<=65535: parser.error('port must be 1–65535')
    print(json.dumps(run(args.host,args.port,args.size_mib),indent=2))


if __name__=='__main__': main()
