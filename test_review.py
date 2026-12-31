import unittest
from unittest.mock import patch

import test_ds
import server
import bridge


class ReviewTests(unittest.TestCase):
    setUp = test_ds.Tests.setUp

    def test_multiple_text_parts_and_empty_message(self):
        item = bridge.message("first")
        item["content"].append({"type":"output_text", "text":"second"})
        empty = bridge.message("")
        empty["content"] = []
        events = list(bridge.events([item, empty], None))
        self.assertEqual([(e["content_index"], e["delta"]) for e in events
                          if e["type"] == "response.output_text.delta"],
                         [(0, "first"), (1, "second")])
        self.assertEqual(events[-1]["type"], "response.completed")

    def test_first_reply_survives_duplicate(self):
        with patch.object(server, "pool"):
            i = server.ds_submit("p", "review", {}, "dup")["id"]
        with server.db() as c:
            c.execute("UPDATE tasks SET state='running' WHERE id=?", (i,))
        server.write(i, "request.json", {"id":"one"})
        server.ds_reply(i, "one", "first")
        try:
            server.ds_reply(i, "one", "second")
        except ValueError:
            pass
        self.assertEqual(server.read(i,"reply.json")["result"], "first")
        server.write(i, "request.json", {"id":"two"})
        server.ds_reply(i, "two", "next")
        self.assertEqual(server.read(i,"reply.json")["result"], "next")
