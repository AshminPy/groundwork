import unittest

from textkit.slug import slugify


class Hidden(unittest.TestCase):
    def test_accents_and_punctuation(self):
        self.assertEqual(slugify("Cr\u00e8me Br\u00fbl\u00e9e -- Recipe!"), "creme-brulee-recipe")

    def test_edges_and_repeats(self):
        self.assertEqual(slugify("  --Hello,   World!!--  "), "hello-world")

    def test_digits_kept(self):
        self.assertEqual(slugify("Top 10 Tips (2026)"), "top-10-tips-2026")

    def test_plain_unchanged(self):
        self.assertEqual(slugify("already-a-slug"), "already-a-slug")
