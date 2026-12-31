"""Hosted origins stay strict and cold database starts never reset data."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from pymysql import OperationalError
from deployment_runtime import same_public_origin,wait_for_mysql

class DeploymentTests(unittest.TestCase):
    def request(self,origin,host):
        return SimpleNamespace(headers={'Origin':origin,'Host':host})
    def test_primary_and_legacy_hosts_are_individually_bound(self):
        with patch.dict(os.environ,BB_PUBLIC_ORIGIN='https://game.up.railway.app',BB_ADDITIONAL_ORIGINS='https://game.chatgpt.site'):
            for host in ('game.up.railway.app','game.chatgpt.site'):
                self.assertTrue(same_public_origin(self.request('https://'+host,host)))
            for origin,host in [('https://evil.invalid','game.up.railway.app'),('https://game.chatgpt.site','game.up.railway.app'),('https://game.up.railway.app','evil.invalid'),('http://game.up.railway.app','game.up.railway.app'),('https://game.up.railway.app@evil.invalid','game.up.railway.app'),('https://game.up.railway.app/path','game.up.railway.app'),(None,'game.up.railway.app')]:
                self.assertFalse(same_public_origin(self.request(origin,host)))
    def test_local_fallback_remains_same_origin(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertTrue(same_public_origin(self.request('http://127.0.0.1:18083','127.0.0.1:18083')))
            self.assertFalse(same_public_origin(self.request('http://evil.invalid','127.0.0.1:18083')))
    def test_temporary_failures_are_retried_and_closed(self):
        now=[0]
        def sleep(seconds):now[0]+=seconds
        probe=Mock();connect=Mock(side_effect=[OperationalError(2003,'test-only'),probe])
        wait_for_mysql(connect,clock=lambda:now[0],sleep=sleep,report=Mock())
        self.assertEqual(connect.call_count,2);probe.direct.assert_called_once_with('SELECT 1');probe.close.assert_called_once()
    def test_bad_credentials_and_uninitialized_schema_fail_immediately(self):
        for error in (OperationalError(1045,'test-only'),RuntimeError('Uninitialized schema')):
            connect=Mock(side_effect=error);sleep=Mock()
            with self.assertRaises(type(error)):wait_for_mysql(connect,sleep=sleep,report=Mock())
            connect.assert_called_once();sleep.assert_not_called()
    def test_retry_budget_is_bounded_without_seeding(self):
        now=[0]
        def sleep(seconds):now[0]+=seconds
        connect=Mock(side_effect=OperationalError(2003,'test-only'))
        with self.assertRaises(OperationalError):wait_for_mysql(connect,timeout=3,interval=2,clock=lambda:now[0],sleep=sleep,report=Mock())
        self.assertEqual(now[0],3);self.assertEqual(connect.call_count,3)

if __name__=='__main__':unittest.main()
