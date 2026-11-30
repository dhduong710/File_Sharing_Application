"""Uninstrumented temporary server + default 100 MiB checkpoint demonstration."""
import json
from support import RunningServer
from scripts.demo_m2 import run

with RunningServer() as server:
    print(json.dumps(run('127.0.0.1',server.port,100,checkpoint=True),indent=2))
