import unittest

from uptime import uptime_pct


class Hidden(unittest.TestCase):
    def test_values(self):
        self.assertEqual(uptime_pct(43170, 43200), 99.93)
        self.assertEqual(uptime_pct(40000, 43200), 92.59)
        self.assertEqual(uptime_pct(0, 100), 0)

    def test_bad_total(self):
        with self.assertRaises(ValueError):
            uptime_pct(1, 0)
