import unittest

from flags import env_flag


class FlagTest(unittest.TestCase):
    def test_unset_uses_default(self):
        self.assertTrue(env_flag("GW_UNSET_FLAG", default=True))
