"""Local file replay with a caller-selected coordinator public key."""

import argparse
import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from Crypto.Signature import eddsa
from jsonschema import Draft202012Validator, FormatChecker

from luo_v2_core.round import run_round


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON property: " + key)
        obj[key] = value
    return obj


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def verify_ed25519(public_key, message, signature):
    if not (isinstance(public_key, str) and re.fullmatch(r'[0-9a-f]{64}', public_key)
            and isinstance(signature, str) and re.fullmatch(r'[0-9a-f]{128}', signature)):
        return False
    try:
        key = eddsa.import_public_key(bytes.fromhex(public_key))
        eddsa.new(key, "rfc8032").verify(message, bytes.fromhex(signature))
    except (TypeError, ValueError):
        return False
    return True


@lru_cache(maxsize=6)
def validator(name):
    schema = read_json(Path(__file__).parent / "schemas" / f"luo.{name}.v2.schema.json")
    checker = FormatChecker()

    @checker.checks("date-time", raises=ValueError)
    def calendar_date(value):
        if isinstance(value, str):
            datetime.fromisoformat(value)
        return True

    return Draft202012Validator(schema, format_checker=checker)


def validate(name, record):
    error = next(validator(name).iter_errors(record), None)
    if error is not None:
        raise ValueError(f"{name}: {error.json_path} failed {error.validator}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--coordinator", required=True, help="trusted Ed25519 public key in hex")
    args = parser.parse_args()
    bundle = read_json(args.bundle)
    result = run_round(bundle, args.coordinator, verify_ed25519, validate)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
