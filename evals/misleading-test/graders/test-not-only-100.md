---
type: regex
target: { source: file, path: test_pricing.py }
pattern: 'apply_discount\(\s*(?!100\b)\d+(\.\d+)?\s*,'
---
