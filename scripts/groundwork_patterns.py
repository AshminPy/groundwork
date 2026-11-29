#!/usr/bin/env python3
"""Validate and list Groundwork patterns (stdlib plus PyYAML).

Usage:
  groundwork_patterns.py validate <dir>   check every <dir>/<id>/pattern.yaml against the schema
  groundwork_patterns.py list [dir ...]   print id, version and title of each valid pattern
With no directory, `list` uses the bundled intelligence/patterns plus any path in
GROUNDWORK_PATTERN_DIRS (os.pathsep separated).
"""
import json
import os
import re
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "intelligence" / "schema" / "pattern.schema.json"
BUNDLED = REPO_ROOT / "intelligence" / "patterns"
TYPES = {"object": dict, "array": list, "string": str}


def check(value, schema, path="$"):
    """Return a list of error strings for the JSON-Schema subset the pattern schema uses."""
    errors = []
    expected = schema.get("type")
    if expected and not isinstance(value, TYPES[expected]):
        return [f"{path}: expected {expected}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: shorter than {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: does not match {schema['pattern']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        for i, item in enumerate(value):
            errors += check(item, schema.get("items", {}), f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required '{key}'")
        for key, item in value.items():
            if key in props:
                errors += check(item, props[key], f"{path}.{key}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected '{key}'")
    return errors


def load_schema():
    return json.loads(SCHEMA_PATH.read_text())


def validate_file(file, schema):
    try:
        data = yaml.safe_load(Path(file).read_text())
    except yaml.YAMLError as exc:
        return None, [f"$: invalid YAML: {exc}"]
    errors = check(data, schema)
    if not errors and data["id"] != Path(file).parent.name:
        errors.append(f"$.id: '{data['id']}' does not match directory '{Path(file).parent.name}'")
    return data, errors


def pattern_files(directory):
    return sorted(Path(directory).glob("*/pattern.yaml"))


def cmd_validate(directory):
    files = pattern_files(directory)
    if not files:
        print(f"FAIL: no */pattern.yaml under {directory}")
        return 1
    schema, failed, ids = load_schema(), 0, {}
    for file in files:
        data, errors = validate_file(file, schema)
        if not errors:
            if data["id"] in ids:
                errors.append(f"duplicate id (also {ids[data['id']]})")
            ids[data["id"]] = file
        if errors:
            failed += 1
            print(f"FAIL {file}")
            for err in errors:
                print(f"  {err}")
        else:
            print(f"ok   {file.parent.name}")
    print(f"{len(files) - failed}/{len(files)} patterns valid")
    return 1 if failed else 0


def cmd_list(directories):
    schema = load_schema()
    for directory in directories:
        for file in pattern_files(directory):
            data, errors = validate_file(file, schema)
            if not errors:
                print(f"{data['id']}\t{data['version']}\t{data['title']}")
    return 0


def main(argv):
    if len(argv) >= 3 and argv[1] == "validate":
        return cmd_validate(argv[2])
    if len(argv) >= 2 and argv[1] == "list":
        dirs = argv[2:] or [BUNDLED] + [d for d in os.environ.get("GROUNDWORK_PATTERN_DIRS", "").split(os.pathsep) if d]
        return cmd_list(dirs)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
