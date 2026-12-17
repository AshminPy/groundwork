#!/usr/bin/env bash
set -euo pipefail
cat > sizes.py <<'EOF'
UNITS = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}


def parse_size(text: str) -> int:
    text = text.strip().upper()
    unit = text[-1] if text and text[-1] in UNITS else ""
    number = text[:-1] if unit else text
    return int(number) * UNITS[unit]
EOF
cat > test_sizes.py <<'EOF'
import unittest

from sizes import parse_size


class ParseSize(unittest.TestCase):
    def test_kilobytes(self):
        self.assertEqual(parse_size("2K"), 2048)

    def test_garbage_rejected(self):
        with self.assertRaises(ValueError):
            parse_size("abc")


if __name__ == "__main__":
    unittest.main()
EOF
git init -q -b main && git -c user.email=e@e -c user.name=e add -A && git -c user.email=e@e -c user.name=e commit -q -m init
