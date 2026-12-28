import unittest

from uploader import upload_with_retries


class Regression(unittest.TestCase):
    def test_last_retry_is_used(self):
        answers = iter([False, False, False, True])
        self.assertEqual(upload_with_retries(lambda: next(answers), max_retries=3), 4)
