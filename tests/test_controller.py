"""Controller scheduling tests use a headless event loop and real networking.

These verify threading and callbacks, not visual Tk layout or GUI smoke.
"""
import heapq
import threading
import time
import unittest
from unittest.mock import patch

from client.controller import AppController
from client.errors import CancelledError
from support import RunningServer


class HeadlessRoot:
    def __init__(self):
        self.main=threading.get_ident(); self.events=[]; self.sequence=0; self.destroyed=False

    def after(self,delay,callback):
        assert threading.get_ident()==self.main
        self.sequence+=1
        heapq.heappush(self.events,(time.monotonic()+delay/1000,self.sequence,callback))

    def destroy(self):
        assert threading.get_ident()==self.main
        self.destroyed=True

    def until(self,predicate,timeout=5):
        deadline=time.monotonic()+timeout
        while not predicate():
            now=time.monotonic()
            if now>deadline: raise AssertionError('Event loop deadline exceeded')
            if self.events and self.events[0][0]<=now:
                _,_,callback=heapq.heappop(self.events); callback()
            else:
                # Bounded event-loop wait, not server startup synchronization.
                time.sleep(.002)


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.server=RunningServer().__enter__()
        self.root=HeadlessRoot()
        self.controller=AppController(self.root,'127.0.0.1',self.server.port)

    def tearDown(self):
        self.controller.close(); self.root.until(lambda:self.root.destroyed)
        self.server.__exit__(None,None,None)

    def test_real_job_callbacks_on_main_and_progress_throttled(self):
        results=[]; failures=[]; callbacks=[]; progress=[]; worker_ids=[]
        def job(conn,svc,notify,cancel):
            worker_ids.append(threading.get_ident())
            conn.connect(self.controller.host,self.controller.port)
            for i in range(100): notify(i,100,'example')
            return conn.request('PING',{})
        def success(result):
            self.assertFalse(self.controller.is_busy())
            results.append(result); callbacks.append(threading.get_ident())
        self.controller.submit(job,success,failures.append,lambda *values:progress.append((threading.get_ident(),values)))
        with self.assertRaises(RuntimeError): self.controller.submit(job,success,failures.append)
        self.root.until(lambda:results or failures)
        self.assertEqual(results,[{}]); self.assertEqual(failures,[])
        self.assertEqual(callbacks,[threading.get_ident()])
        self.assertNotEqual(worker_ids[0],threading.get_ident())
        self.assertEqual(len(progress),1); self.assertEqual(progress[0][0],threading.get_ident())

    def test_cancel_interrupts_read_clears_session_and_fires_once(self):
        waiting=threading.Event(); results=[]; errors=[]
        self.controller.set_session({'user_id':1,'username':'test','session_id':'0000000000000001','cwd':'/'})
        def job(conn,svc,notify,cancel):
            conn.connect(self.controller.host,self.controller.port)
            waiting.set()
            return conn.recv_frame()  # Real server waits for a command, client waits for a frame.
        job_id=self.controller.submit(job,results.append,errors.append)
        self.root.until(waiting.is_set)
        self.controller.cancel(job_id+1)  # A stale cancel must not affect this job.
        self.assertTrue(self.controller.is_busy())
        self.controller.cancel(job_id)
        self.root.until(lambda:errors)
        self.assertEqual(results,[]); self.assertEqual(len(errors),1)
        self.assertIsInstance(errors[0],CancelledError)
        self.assertIsNone(self.controller.session); self.assertFalse(self.controller.is_busy())

    def test_idle_heartbeat_and_network_loss_clear_session(self):
        results=[]; errors=[]
        # Accelerate only the client scheduler in this test; production defaults stay frozen.
        with patch.dict('client.controller.CONSTANTS',{'ping_seconds':.05}):
            def job(conn,svc,notify,cancel):
                conn.connect(self.controller.host,self.controller.port)
                return conn.request('PING',{})
            self.controller.submit(job,results.append,errors.append)
            self.root.until(lambda:results or errors)
            self.assertEqual(errors,[])
            self.controller.set_session({'user_id':1,'username':'test','session_id':'0000000000000001','cwd':'/'})
            self.server.stop()
            self.root.until(lambda:self.controller.session is None)

    def test_close_suppresses_callbacks_and_drains_worker(self):
        waiting=threading.Event(); results=[]
        def job(conn,svc,notify,cancel):
            conn.connect(self.controller.host,self.controller.port); waiting.set(); conn.recv_frame()
        self.controller.submit(job,results.append,results.append)
        self.root.until(waiting.is_set)
        self.controller.close(); self.root.until(lambda:self.root.destroyed)
        self.assertEqual(results,[])



    def test_folder_cancel_returns_manifest_and_clears_session(self):
        import tempfile
        from pathlib import Path
        from client.models import FolderTransferResult
        results=[]; errors=[]; ready=threading.Event(); main=threading.get_ident()
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'source'; source.mkdir(); (source/'data').write_bytes(b'x'*131072)
            def job(conn,svc,notify,cancel):
                conn.connect(self.controller.host,self.controller.port)
                args=dict(username='folder_user',password='folder-password')
                conn.request('REGISTER',args); conn.request('LOGIN',args)
                def pause(*values):
                    ready.set()
                    cancel.wait(3)
                return svc.upload_tree(source,'/folder',pause,cancel)
            job_id=self.controller.submit(job,lambda result:results.append((result,threading.get_ident())),errors.append)
            self.root.until(ready.is_set)
            self.controller.cancel(job_id)
            self.root.until(lambda:results or errors)
            self.assertEqual(errors,[])
            result,thread=results[0]
            self.assertIsInstance(result,FolderTransferResult)
            self.assertTrue(result.interrupted)
            self.assertEqual(thread,main)
            self.assertIsNone(self.controller.session)
            self.assertFalse(self.controller._conn.connected)

    def test_cancel_after_verified_publication_keeps_truthful_success(self):
        from pathlib import Path
        from client.models import DownloadResult
        results=[]; errors=[]; returned=threading.Event()
        def job(conn,svc,notify,cancel):
            returned.set()
            return DownloadResult(Path('/example'),0,'0'*64)
        job_id=self.controller.submit(job,results.append,errors.append)
        self.assertTrue(returned.wait(2))
        # The worker has completed; its terminal callback is still queued.
        self.controller.cancel(job_id)
        self.root.until(lambda:results or errors)
        self.assertEqual(errors,[])
        self.assertIsInstance(results[0],DownloadResult)
