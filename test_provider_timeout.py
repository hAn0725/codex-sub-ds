import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile

import bridge
import server


class ProviderTimeout(unittest.TestCase):
    def test_slow_response_is_distinct_from_connect_failure(self):
        with bridge.Bridge('opendesign', lambda _: None, lambda: None) as b, \
             patch.object(bridge, 'key', return_value='dummy'), \
             patch.object(bridge.httpx, 'stream', side_effect=bridge.httpx.ReadTimeout('slow')) as post:
            with self.assertRaisesRegex(ValueError, 'provider-read-timeout'):
                b.handle({'reasoning': {'effort': 'max'}, 'tools': [], 'input': []})
            timeout = post.call_args.kwargs['timeout']
            self.assertLess(timeout.connect, 30)
            self.assertGreater(timeout.read, 120)
            self.assertLess(timeout.read, server.LIMIT)

    def test_slow_turn_is_not_repeated_on_primary(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as td, patch.object(server, 'DATA', Path(td).parent), \
             patch.object(server, 'key', return_value='dummy'), \
             patch.object(server, 'run', side_effect=[RuntimeError('provider-read-timeout'), 'ok']) as run:
            with self.assertRaisesRegex(RuntimeError,'provider-read-timeout'):
                server.route(Path(td), '', lambda _: None, lambda: None)
            self.assertEqual([call.args[2] for call in run.call_args_list], ['opendesign'])
