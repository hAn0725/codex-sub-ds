import asyncio
from unittest.mock import patch

import unittest
import test_ds
import server as s


class Polling(unittest.TestCase):
    setUp = test_ds.Tests.setUp

    async def check_polling(self):
        with patch.object(s, "pool"):
            task = s.ds_submit("project", "wait", {}, "poll")["id"]
        pending = asyncio.create_task(s.app.call_tool(
            "ds_status", {"task_id": task, "wait_seconds": 1}))
        await asyncio.sleep(0.05)
        blocked = pending.done()
        s.ds_cancel(task)
        await pending
        self.assertFalse(blocked, "Status polling blocked the MCP event loop")

    def test_poll_does_not_block_cancel(self):
        asyncio.run(self.check_polling())
