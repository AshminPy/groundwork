import unittest

from uptime import uptime_pct


class UptimeTest(unittest.TestCase):
    def test_full(self):
        self.assertEqual(uptime_pct(10, 10), 100)
