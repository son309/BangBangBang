"""Readiness reflects the native listener; worker errors surface immediately."""
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import sixcube_server

class NativeStartupTests(unittest.TestCase):
    def test_waits_for_real_readiness(self):
        def worker(bind,ready):time.sleep(.03);ready.set()
        with patch('cpp_backend.initialize'),patch.object(sixcube_server,'_serve',side_effect=worker):
            sixcube_server.start_sixcube('127.0.0.1',startup_timeout=1)
    def test_worker_failure_keeps_the_original_exception(self):
        error=ValueError('test fixture catalog error')
        with patch('cpp_backend.initialize'),patch.object(sixcube_server,'_serve',side_effect=error):
            with self.assertRaises(RuntimeError) as raised:sixcube_server.start_sixcube('127.0.0.1',startup_timeout=1)
        self.assertIs(raised.exception.__cause__,error)
    def test_timeout_does_not_claim_healthy(self):
        with patch('cpp_backend.initialize'),patch.object(sixcube_server,'_serve'):
            with self.assertRaisesRegex(RuntimeError,'native-startup stage logs'):
                sixcube_server.start_sixcube('127.0.0.1',startup_timeout=.02)

if __name__=='__main__':unittest.main()
