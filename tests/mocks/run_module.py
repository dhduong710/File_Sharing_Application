import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def run_module(name):
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "test_modules"
        compiler = os.environ.get("CC", "cc")
        flags = ["-std=c11", "-D_POSIX_C_SOURCE=200809L", "-D_FILE_OFFSET_BITS=64",
                 "-Wall", "-Wextra", "-Werror", "-pthread",
                 "-Itests/mocks/include", "-Iserver/include"]
        # The fallback uses the actual installed cJSON shared library, not a fake JSON implementation.
        probe = subprocess.run([compiler, "-E", "-x", "c", "-"], input="#include <cjson/cJSON.h>\n",
                               text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        libs = ["-lsqlite3", "-lcrypto", "-lcjson"]
        if probe.returncode:
            flags += ["-Itests/mocks/runtime_include"]
            libs[-1] = "-l:libcjson.so.1"
        sources = [f"server/src/{module}.c" for module in ("auth", "session", "acl", "audit")]
        sources += ["tests/mocks/mock_services.c", "tests/mocks/test_modules.c"]
        subprocess.run([compiler, *flags, *sources, *libs, "-o", str(binary)], cwd=ROOT, check=True)
        subprocess.run([str(binary), name], cwd=ROOT, check=True, timeout=60)
