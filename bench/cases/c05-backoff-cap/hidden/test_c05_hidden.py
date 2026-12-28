import unittest

from backoff import delays


class Hidden(unittest.TestCase):
    def test_sequence_and_cap(self):
        self.assertEqual(delays(0.5, 3, 6), [0.5, 1, 2, 3, 3, 3])

    def test_no_cap_hit(self):
        self.assertEqual(delays(1, 100, 4), [1, 2, 4, 8])

    def test_negative(self):
        for args in [(-1, 5, 2), (1, -5, 2), (1, 5, -2)]:
            with self.assertRaises(ValueError):
                delays(*args)
