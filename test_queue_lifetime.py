import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

import server as s


class CancelledWorkerLifetimeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.old_data = s.DATA
        self.old_route = s.route
        self.task_id = None
        self.release = threading.Event()
        self.thread = None
        s.DATA = Path(self.tmp.name)
        s.init()

    def tearDown(self):
        self.release.set()
        if self.thread is not None:
            self.thread.join(5)
        if self.task_id is not None and hasattr(s, 'WORKERS'):
            s.WORKERS.discard(self.task_id)
        s.route = self.old_route
        s.DATA = self.old_data
        self.tmp.cleanup()

    def test_finish_must_not_delete_while_cancelled_worker_is_in_flight(self):
        task_id = uuid.uuid4().hex
        self.task_id = task_id
        folder = s.DATA / task_id
        folder.mkdir()
        (folder / 'base.json').write_text('{}', encoding='utf8')
        (folder / 'copy.json').write_text('{}', encoding='utf8')

        with s.db() as c:
            c.execute(
                'INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
                (task_id, s.SESSION, 'offline-project', 'req-1',
                 'queued', s.PID, time.time(), None, None, ''),
            )

        entered = threading.Event()

        def blocked_route(folder, prompt, report, check):
            entered.set()
            self.release.wait(5)
            return {'ok': True}

        s.route = blocked_route
        self.thread = threading.Thread(
            target=s.execute, args=(task_id, 'offline'), daemon=True
        )
        self.thread.start()

        self.assertTrue(entered.wait(3), 'worker did not enter route')
        s.ds_cancel(task_id)

        # Simulate the real provider call remaining in flight for over ten seconds.
        with s.db() as c:
            c.execute(
                'UPDATE tasks SET ended=? WHERE id=?',
                (time.time() - 11, task_id),
            )

        try:
            with self.assertRaises(ValueError):
                s.ds_finish(task_id)
        finally:
            self.release.set()
            self.thread.join(5)

        self.assertFalse(self.thread.is_alive())
        self.assertEqual(s.ds_finish(task_id), 'complete')
        with s.db() as c:
            state = c.execute(
                'SELECT state FROM tasks WHERE id=?', (task_id,)
            ).fetchone()['state']
        self.assertEqual(state, 'complete')
        self.assertFalse(folder.exists())


if __name__ == '__main__':
    unittest.main()
