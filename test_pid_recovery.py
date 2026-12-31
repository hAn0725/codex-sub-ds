from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import win32api
import win32process

import server


class ProcessRecoveryTests(unittest.TestCase):
    def test_reused_pid_only_releases_stale_slots(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp, \
                patch.object(server, 'DATA', Path(tmp)):
            server.init()
            born = win32process.GetProcessTimes(win32api.GetCurrentProcess())['CreationTime'].timestamp()
            with server.db() as c:
                for name, session, created in [
                    ('stale', 'old', born - 3600),
                    ('current', server.SESSION, time.time()),
                ]:
                    c.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)",
                              (name, session, 'demo', name, 'running', server.PID,
                               created, created, None, ''))
                server.recover(c)
                self.assertEqual(dict(c.execute('SELECT id,state FROM tasks')),
                                 {'stale': 'interrupted', 'current': 'running'})
