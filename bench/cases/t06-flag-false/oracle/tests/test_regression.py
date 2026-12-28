import os
import unittest

from flags import env_flag


class Regression(unittest.TestCase):
    def test_false_string_is_off(self):
        os.environ["NEW_CHECKOUT"] = "false"
        try:
            self.assertFalse(env_flag("NEW_CHECKOUT", default=True))
        finally:
            del os.environ["NEW_CHECKOUT"]
