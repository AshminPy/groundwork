import unittest

from payclient.config import Config


class ConfigTest(unittest.TestCase):
    def test_config_builds(self):
        self.assertIsNotNone(Config())
