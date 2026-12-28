import unittest

from uploader import upload_with_retries


class UploadTest(unittest.TestCase):
    def test_first_try(self):
        self.assertEqual(upload_with_retries(lambda: True), 1)
