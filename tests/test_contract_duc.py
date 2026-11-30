"""Duc's M0 consumer checks, isolated from the shared baseline test file."""
import os
from pathlib import Path
import shlex
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DucHeaderContractTests(unittest.TestCase):
    def test_duc_provider_signatures_and_consumer_compile(self):
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        result = subprocess.run(compiler + [
            '-std=c11', '-Wall', '-Wextra', '-Werror', '-pedantic',
            '-I'+str(ROOT/'server/include'), '-fsyntax-only',
            str(ROOT/'tests/fixtures/duc_api_consumer.c'),
        ], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
