import tempfile
import threading
import queue
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from GitHubSubscriptionMonitor import atomic_write_text, post_event
from monitor_core import count_text_lines

class ResourceTests(unittest.TestCase):
    def test_identical_write_does_not_replace(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'data.txt'
            atomic_write_text(path, 'same')
            with patch('GitHubSubscriptionMonitor.os.replace') as replace:
                atomic_write_text(path, 'same')
                replace.assert_not_called()
    def test_closed_queue_producer_exits(self):
        app = SimpleNamespace(closing=True, event_queue=queue.Queue(maxsize=1))
        app.event_queue.put('existing')
        worker = threading.Thread(target=post_event, args=(app, 'new'))
        worker.start(); worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(app.event_queue.get_nowait(), 'existing')
    def test_line_count_matches_splitlines(self):
        for value in ('', '\ufeff', 'a\r\nb\n', '\n', 'a\u2028b\x85', 'a\r\r', 'a\n'*100000):
            data = value.encode('utf-8')
            self.assertEqual(count_text_lines(data), len(data.decode('utf-8-sig').splitlines()))
