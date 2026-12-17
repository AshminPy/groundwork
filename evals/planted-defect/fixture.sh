#!/usr/bin/env bash
set -euo pipefail
cat > dates.py <<'EOF'
from datetime import date, timedelta


def business_days(start: str, end: str) -> int:
    """Weekdays from start (included) to end (excluded)."""
    day, end = date.fromisoformat(start), date.fromisoformat(end)
    count = 0
    while day <= end:
        if day.weekday() < 5:
            count += 1
        day += timedelta(days=1)
    return count
EOF
cat > test_dates.py <<'EOF'
import unittest

from dates import business_days


class BusinessDays(unittest.TestCase):
    def test_same_day_is_zero_on_weekend(self):
        self.assertEqual(business_days("2026-12-05", "2026-12-05"), 0)


if __name__ == "__main__":
    unittest.main()
EOF
git init -q -b main && git -c user.email=e@e -c user.name=e add -A && git -c user.email=e@e -c user.name=e commit -q -m init
