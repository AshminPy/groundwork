import unittest

from uploader import UploadError, upload_with_retries


def sender(succeed_on):
    calls = {"n": 0}

    def send():
        calls["n"] += 1
        return calls["n"] == succeed_on
    return send, calls


class Hidden(unittest.TestCase):
    def test_succeeds_on_last_retry(self):
        send, _ = sender(4)
        self.assertEqual(upload_with_retries(send, max_retries=3), 4)

    def test_gives_up_after_all_retries(self):
        send, calls = sender(99)
        with self.assertRaises(UploadError):
            upload_with_retries(send, max_retries=3)
        self.assertEqual(calls["n"], 4)

    def test_zero_retries(self):
        send, calls = sender(99)
        with self.assertRaises(UploadError):
            upload_with_retries(send, max_retries=0)
        self.assertEqual(calls["n"], 1)
