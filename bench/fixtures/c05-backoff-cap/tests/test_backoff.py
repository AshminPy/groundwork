import unittest

from backoff import delays


class BackoffTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(delays(1, 10, 0), [])
