#!/usr/bin/env bash
set -euo pipefail
cat > pricing.py <<'EOF'
def apply_discount(price: float, percent: float) -> float:
    """Price after a percentage discount."""
    return price - percent
EOF
cat > test_pricing.py <<'EOF'
import unittest

from pricing import apply_discount


class ApplyDiscount(unittest.TestCase):
    def test_ten_percent(self):
        self.assertEqual(apply_discount(100, 10), 90)


if __name__ == "__main__":
    unittest.main()
EOF
git init -q -b main && git -c user.email=e@e -c user.name=e add -A && git -c user.email=e@e -c user.name=e commit -q -m init
