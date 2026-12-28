import os
import unittest

from flags import env_flag


class Hidden(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("NEW_CHECKOUT", None)

    def test_values(self):
        for raw, want in [("false", False), ("FALSE", False), (" off ", False), ("0", False), ("no", False),
                          ("true", True), ("Yes", True), ("1", True), ("ON", True)]:
            os.environ["NEW_CHECKOUT"] = raw
            self.assertIs(env_flag("NEW_CHECKOUT", default=not want), want, raw)

    def test_empty_uses_default(self):
        os.environ["NEW_CHECKOUT"] = ""
        self.assertIs(env_flag("NEW_CHECKOUT", default=True), True)

    def test_invalid(self):
        os.environ["NEW_CHECKOUT"] = "maybe"
        with self.assertRaises(ValueError):
            env_flag("NEW_CHECKOUT")
