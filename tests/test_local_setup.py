"""Local-only reset boundaries and private environment configuration."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import setup_local
from auth_store import Store,verify_password
import storage
from mysql_support import MySQLFixture

class LocalSetupTests(unittest.TestCase):
    def test_remote_and_system_databases_are_refused_before_connect(self):
        for url in ('mysql://root@railway.internal/game','mysql://root@localhost/mysql','mysql://root@127.0.0.1/sys'):
            with self.assertRaises(ValueError):setup_local.setup(url,'operator-test','player-test',reset=True)
    def test_private_configuration_preserves_other_settings(self):
        fixture=MySQLFixture()
        try:
            with tempfile.TemporaryDirectory() as directory:
                path=Path(directory)/'.env'
                path.write_text('MYSQL_ROOT_PASSWORD=fixture-only\nUNRELATED_SETTING=keep\nBB_DASHBOARD_USERNAME=old\n')
                with patch.object(setup_local,'LOCAL_CONFIG',path):
                    result=setup_local.setup(fixture.url,'operator-test','player-test',reset=True)
                text=path.read_text()
                self.assertIn('MYSQL_ROOT_PASSWORD=fixture-only',text)
                self.assertIn('UNRELATED_SETTING=keep',text)
                self.assertNotIn('BB_DASHBOARD_USERNAME=old',text)
                self.assertNotIn('operator-test',text)
                self.assertNotIn('player-test',text)
                if os.name!='nt':self.assertEqual(path.stat().st_mode&0o777,0o600)
                values=dict(line.split('=',1) for line in text.splitlines() if line and not line.startswith('#'))
                self.assertTrue(verify_password('operator-test',values['BB_DASHBOARD_PASSWORD_SALT'],values['BB_DASHBOARD_PASSWORD_HASH']))
                self.assertEqual(result['player'],'son')
                self.assertTrue(Store().login('son','player-test')['success'])
                with storage.connection() as db:self.assertEqual([r[0] for r in db.execute('SELECT username FROM users')],['son'])
        finally:fixture.close()

if __name__=='__main__':unittest.main()
