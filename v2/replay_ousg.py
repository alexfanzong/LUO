"""Recompute the two disclosed OUSG settlements. No transport or live identities."""
import argparse
import json
from pathlib import Path

from luo_v2_bt.dry_run import business_result
from luo_v2_core.protocol import digest
from luo_v2_core.settlement import settle
from offline import read_json, validate

FIXTURES = Path(__file__).resolve().parent / "examples" / "ousg"
# Canonical hashes pin the public projections separately from the historical results.
INPUTS = (
    "0d3d729e084169c8c9653a268bc0526b4428b8daa8bbd5ecbef17c128f3bd295",
    "2fa658e36c821cebe61ba29e05ad89f57e2a95c6ade781f4b419df8fed443ddc",
)
BUSINESS = (
    "2403fe5ff24318e619526e486e2a5bffcc1b5a227c76ce914b9c34e211abec5d",
    "9fd8ed87d497517da72e6b0e81afdc9dcb4e53300b2d922542a7416b92913c41",
)
FIRST_LEDGER = "524ccbcbc26b5425ff30958559fb0f4e6f063a3c75c40e053d200331214014b1"


def calculate(fixture, previous=None):
    m = fixture["manifest"]
    roster = {uid: f"slot-{uid}" for uid in fixture["uids"]}
    # business_result uses only the UID-to-contribution index of disclosed reveals.
    # Never present this projection as a signed receiver journal.
    rows, reveal_index = [], []
    for row in fixture["reviews"]:
        uid = row["uid"]
        item = dict(row["contribution"], task_id=m["task_id"], round_id=m["round_id"])
        reveal_index.append(dict(uid=uid, contribution_id=item["contribution_id"], phase="reveal", reason="revealed"))
        rows.append((uid, item, row["verification"], row["finding"]))
    result = settle(m, roster, rows, {}, previous)
    for name in ("knowledge_ledger", "contribution_ledger", "map_packet"):
        validate(name, result[name])
    for verdict in result["verifications"]:
        validate("verification", verdict)
    business = business_result(dict(result, audit=reveal_index), previous)
    return result, digest(business)


def replay(fixtures):
    if len(fixtures) != 2:
        raise ValueError("Expected two OUSG fixtures")
    results = []
    previous = None
    for i, fixture in enumerate(fixtures):
        if digest(fixture) != INPUTS[i]:
            raise ValueError(f"Round {i+1} input digest mismatch")
        result, fingerprint = calculate(fixture, previous)
        previous = result["knowledge_ledger"]
        if i == 0 and digest(previous) != FIRST_LEDGER:
            raise ValueError("First knowledge ledger differs from the archived parent")
        if fingerprint != BUSINESS[i]:
            raise ValueError(f"Round {i+1} business digest mismatch")
        results.append(dict(result, business_digest=fingerprint))
    return results


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--json", action="store_true", help="Include both ledgers and item decisions")
    args = cli.parse_args()
    results = replay([read_json(FIXTURES / name) for name in ("round1.json", "round2.json")])
    if args.json:
        print(json.dumps(results, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
        return
    print("OUSG | offline settlement replay | reviewed inputs | no network")
    for i, result in enumerate(results, 1):
        ledger = result["contribution_ledger"]
        scores = [row["contribution_units"] for row in ledger["miners"]]
        print(f"Round {i}  scores {scores}  unearned {ledger['unearned_units']}")
        for item in result["verifications"]:
            print(" ", item["contribution_id"], item["outcome"], item["value_kind"] or "-")
        print("  ledger SHA256  ", result["map_packet"]["ledger_hash"])
        print("  business SHA256", result["business_digest"])
    print("PASS | both business digests and the cross-round knowledge ledger match")


if __name__ == "__main__":
    main()
