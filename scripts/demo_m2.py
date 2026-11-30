"""Reproducible M2 demo against a real server; no test mocks or seeded database."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import tempfile
import threading

from client.connection import FspConnection
from client.errors import FspError
from client.transfer import TransferService


def expect(code, fn):
    try: fn()
    except FspError as exc:
        if exc.code == code: return
        raise
    raise AssertionError('Expected ' + code)


def run(host, port, size_mib):
    connections=[]
    cancel=threading.Event()
    progress=lambda *args:None
    try:
        def account(prefix):
            conn=FspConnection(); connections.append(conn); conn.connect(host,port)
            username=prefix+'_'+secrets.token_hex(5); password=secrets.token_urlsafe(24)
            conn.request('REGISTER',dict(username=username,password=password))
            conn.request('LOGIN',dict(username=username,password=password))
            return conn,username
        alice,alice_name=account('alice'); bob,bob_name=account('bob')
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
