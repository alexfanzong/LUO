"""Run from v2 with a Python environment containing jsonschema."""

import copy
import json
import unittest
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "contracts"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def changed(record, changes):
    """Apply the simple object and array paths used by the public fixtures."""
    result = copy.deepcopy(record)
    for pointer, value in changes.items():
        parts = pointer[1:].split("/")
        target = result
        for key in parts[:-1]:
            target = target[int(key)] if isinstance(target, list) else target[key]
        target[parts[-1]] = value
    return result


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.round = read_json(EXAMPLES / "round.json")
        cls.cases = read_json(EXAMPLES / "cases.json")
        cls.validators = {}
        formats = FormatChecker()
        @formats.checks("date-time", raises=ValueError)
        def valid_timestamp(value):
            if isinstance(value, str):
                datetime.fromisoformat(value)
            return True
        for path in sorted((ROOT / "schemas").glob("*.schema.json")):
            schema = read_json(path)
            Draft202012Validator.check_schema(schema)
            name = path.name.split(".")[1]
            cls.validators[name] = Draft202012Validator(schema, format_checker=formats)

    def test_reference_round(self):
        self.assertEqual(len(self.validators), 6)
        self.assertEqual(self.validators.keys(), self.round.keys())
        for name, record in self.round.items():
            with self.subTest(name=name):
                self.validators[name].validate(record)

    def test_positive_variants(self):
        for case in self.cases["valid_variants"]:
            with self.subTest(case=case["case"]):
                name = case["schema"]
                self.validators[name].validate(changed(self.round[name], case["changes"]))

    def test_negative_variants(self):
        for case in self.cases["invalid_variants"]:
            with self.subTest(case=case["case"]):
                name = case["schema"]
                instance = changed(self.round[name], case["changes"])
                observed = {
                    ("".join(f"/{part}" for part in error.absolute_path), error.validator)
                    for error in self.validators[name].iter_errors(instance)
                }
                self.assertIn((case["expected_path"], case["keyword"]), observed)
