"""Wall-clock production deadlines, deliberately separate from quick tests."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import threading
import time
import unittest

from client import protocol
from support import RunningServer, request


class DeadlineAcceptance(unittest.TestCase):
    def test_s07_s24_real_idle_progress_absolute_deadlines_and_heartbeat(self):
        with RunningServer() as server:
            sockets=[]
            def login(user):
                sock=server.raw(); sockets.append(sock); sock.settimeout(140)
                args=dict(username=user,password='deadline-password')
                self.assertEqual(request(sock,1,'REGISTER',args)['status'],'OK')
                self.assertEqual(request(sock,2,'LOGIN',args)['status'],'OK')
                return sock
            idle=login('idle_user'); idle_start=time.monotonic()
            upload=login('upload_user')
            request(upload,3,'UPLOAD_INIT',dict(path='/stalled',size=1,sha256=hashlib.sha256(b'x').hexdigest()))
            upload_start=time.monotonic()
            partial=login('partial_user'); partial.sendall(b'F'); partial_start=time.monotonic()
            trickle=login('trickle_user')
            trickle.sendall(protocol.HEADER.pack(b'FSH1',1,1,0,1000)+b' ')
            trickle_start=time.monotonic()
            heartbeat=login('ping_user'); stop=threading.Event()
            def await_close(sock,start,minimum,maximum):
                self.assertEqual(sock.recv(1),b'')
                elapsed=time.monotonic()-start
                self.assertGreaterEqual(elapsed,minimum); self.assertLess(elapsed,maximum)
                return round(elapsed,3)
            def feed():
                while not stop.wait(5):
                    try: trickle.sendall(b' ')
                    except OSError: return
            def ping():
                rid=3
                while not stop.wait(20):
                    self.assertEqual(request(heartbeat,rid,'PING',{})['status'],'OK'); rid+=1
                return rid
            try:
                with ThreadPoolExecutor(max_workers=6) as pool:
                    feeder=pool.submit(feed); pinger=pool.submit(ping)
                    futures=[pool.submit(await_close,*args) for args in (
                        (idle,idle_start,118,132),(upload,upload_start,28,42),
                        (partial,partial_start,28,42),(trickle,trickle_start,58,72))]
                    try: elapsed=[f.result(timeout=140) for f in futures]
                    finally: stop.set()
                    feeder.result(timeout=6); rid=pinger.result(timeout=6)
                self.assertEqual(request(heartbeat,rid,'PWD',{})['data']['cwd'],'/')
                with server.raw() as retry:
                    self.assertEqual(request(retry,1,'LOGIN',dict(username='idle_user',password='deadline-password'))['status'],'OK')
                with server.raw() as retry:
                    self.assertEqual(request(retry,1,'LOGIN',dict(username='upload_user',password='deadline-password'))['status'],'OK')
                    self.assertEqual(request(retry,2,'MKDIR',dict(path='/stalled'))['status'],'OK')
                print(f'\nProduction deadlines seconds: idle={elapsed[0]}, upload no-progress={elapsed[1]}, partial header={elapsed[2]}, trickle absolute={elapsed[3]}; idle heartbeat survived')
            finally:
                stop.set()
                for sock in sockets: sock.close()
