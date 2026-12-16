"""Unsigned Finney testnet rehearsal. No transaction or wallet interface."""
import argparse
import hashlib
import json
from pathlib import Path

from luo_v2_core.round import run_round
from offline import read_json, validate, verify_ed25519
from . import plan_c_chain as chain
from .__main__ import check_sdk

EXAMPLE_COORDINATOR = "306615ae499a0afae23a552d1fe7dc7d08c823cf0e59647b5e5f7978ecb60b55"
EXAMPLE_ROUND = Path(__file__).resolve().parents[1] / "examples/offline/signed-round.json"
MAX_BURN = 10_000_000  # Suggested rehearsal ceiling in rao, never spending authority.
require = chain.require
uint = chain.uint


def source(path, trusted_coordinator):
    return run_round(read_json(path), trusted_coordinator, verify_ed25519, validate)["contribution_ledger"]


def example(netuid):
    """Synthetic public IDs only. Slot 1 maps to UID 4, UID 3 belongs to a bystander."""
    chain.check_id(netuid)
    def identifier(i):
        return "0x" + hashlib.sha256(f"luo-simulation-{i}".encode()).hexdigest()

    p = {"netuid": netuid, "registered_at": 9_000_000, "owner": identifier(0),
         "validator": identifier(1), "miners": [
             {"slot": i, "coldkey": identifier(10+i), "hotkey": identifier(20+i)}
             for i in (1, 2, 3)]}
    rows = [dict(uid=0, reverse=0, hotkey=p["validator"], coldkey=p["owner"])]
    for uid, miner in zip((4, 1, 2), p["miners"]):
        rows.append(dict(uid=uid, reverse=uid, hotkey=miner["hotkey"], coldkey=miner["coldkey"]))
    s = dict(netuid=netuid, registered_at=p["registered_at"], owner=p["owner"],
             validator=p["validator"], owned=[p["validator"]], rows=rows,
             genesis=chain.GENESIS, height=9_005_200, spec=502, tx=3,
             SubnetState="Started", SubnetEmissionEnabled=True, SubtokenEnabled=True,
             FirstEmissionBlockNumber=9_005_000, MechanismCountCurrent=1, SubnetworkN=5,
             ValidatorPermit=[True, False, False, False, False], LastUpdate=[9_004_900]*5,
             MinAllowedWeights=1, MaxWeightsLimit=65535, WeightsSetRateLimit=100,
             CommitRevealWeightsEnabled=True, CommitRevealWeightsVersion=4, WeightsVersionKey=0,
             RevealPeriodEpochs=1, Tempo=360, ActivityCutoffFactorMilli=13889,
             LastEpochBlock=9_005_040, PendingEpochAt=0, SubnetEpochIndex=14,
             BlocksSinceLastStep=160, MaxRegistrationsPerBlock=1, RegistrationsThisBlock=0,
             TargetRegistrationsPerInterval=2, RegistrationsThisInterval=0,
             NetworkRegistrationAllowed=True, CollateralLockShare=0, Burn=5_000_000)
    return p, s


def registration_check(s, limit):
    require(uint(limit, MAX_BURN) and limit > 0, "invalid burn limit")
    fields = ("Burn", "MaxRegistrationsPerBlock", "RegistrationsThisBlock",
              "TargetRegistrationsPerInterval", "RegistrationsThisInterval", "CollateralLockShare")
    require(all(uint(s[k]) for k in fields), "missing price or registration limits")
    if s["NetworkRegistrationAllowed"] is not True or s["CollateralLockShare"] != 0:
        return "review_registration_policy"
    if (s["RegistrationsThisBlock"] >= s["MaxRegistrationsPerBlock"] or
            s["RegistrationsThisInterval"] >= 3 * s["TargetRegistrationsPerInterval"]):
        return "wait_capacity"
    return "quote_within_limit" if 0 < s["Burn"] <= limit else "wait_price"


def identities(profile, state):
    """Bind logical slots to observed UID and reciprocal owner indexes, never list order."""
    chain.check_profile(state["netuid"], profile)
    require(state["genesis"] == chain.GENESIS and (state["spec"], state["tx"]) == (502, 3),
            "wrong network or runtime")
    require(state["registered_at"] == profile["registered_at"] and
            uint(state["height"]) and state["height"] >= profile["registered_at"] and
            state["owner"] == profile["owner"] and state["validator"] == profile["validator"],
            "wrong registration or owner")
    require(state["SubnetEmissionEnabled"] is True, "Plan C requires confirmed pool eligibility")
    count = state["SubnetworkN"]
    require(uint(count, 256) and count >= 1 and len(state["rows"]) == 4, "unexpected roster")
    owned = state["owned"]
    require(isinstance(owned, list) and profile["validator"] in owned, "owner list unavailable")
    expected = [(profile["validator"], profile["owner"])]
    expected += [(m["hotkey"], m["coldkey"]) for m in profile["miners"]]
    mapping = {}
    for slot, (row, (hot, cold)) in enumerate(zip(state["rows"], expected, strict=True)):
        if row is None and slot:
            continue
        require(row is not None and row["hotkey"] == hot and row["coldkey"] == cold,
                "unexpected hotkey or owner")
        require((hot in owned) == (slot == 0), "owner-associated miner or inconsistent ownership")
        uid = row["uid"]
        require(uint(uid, count-1) and uint(row["reverse"]) and row["reverse"] == uid
                and uid not in mapping.values() and (uid == 0) == (slot == 0),
                "duplicate, reversed or misplaced UID")
        mapping[slot] = uid
    return mapping


def preview(profile, s, ledger):
    from bittensor.utils.weight_utils import convert_weights_and_uids_for_emit
    import numpy as np

    mapping = identities(profile, s)
    require(len(mapping) == 4, "missing registered miner")
    first = s["FirstEmissionBlockNumber"]
    require(s["SubnetState"] == "Started" and s["SubtokenEnabled"] is True
            and uint(first) and profile["registered_at"] <= first <= s["height"],
            "activation not confirmed")
    require(s["CommitRevealWeightsEnabled"] is True and s["CommitRevealWeightsVersion"] == 4
            and s["RevealPeriodEpochs"] == 1 and s["MechanismCountCurrent"] == 1
            and s["WeightsVersionKey"] == 0, "weight protocol changed")
    n = s["SubnetworkN"]
    require(len(s["ValidatorPermit"]) == n and s["ValidatorPermit"][0] is True
            and len(s["LastUpdate"]) == n and uint(s["LastUpdate"][0], s["height"])
            and uint(s["WeightsSetRateLimit"]) and
            s["height"] - s["LastUpdate"][0] > s["WeightsSetRateLimit"], "permit or rate limit")
    require(uint(s["Tempo"]) and s["Tempo"] > 0 and uint(s["LastEpochBlock"], s["height"])
            and s["PendingEpochAt"] == 0 and uint(s["SubnetEpochIndex"])
            and uint(s["BlocksSinceLastStep"], s["Tempo"]-1)
            and s["height"] - s["LastEpochBlock"] == s["BlocksSinceLastStep"]
            and uint(s["ActivityCutoffFactorMilli"]) and s["ActivityCutoffFactorMilli"] > 0,
            "unexpected epoch schedule")
    require(len(ledger["miners"]) == 3, "need three signed slots")
    scores = {}
    for miner in ledger["miners"]:
        slot, points = miner["uid"], miner["contribution_units"]
        require(uint(slot, 3) and slot > 0 and uint(points) and mapping[slot] not in scores,
                "invalid score or duplicate slot")
        scores[mapping[slot]] = points
    unearned = ledger["unearned_units"]
    require(uint(unearned) and uint(ledger["total_units"]) and sum(scores.values()) > 0 and
            sum(scores.values()) + unearned == ledger["total_units"], "invalid budget")
    dest = sorted(i for i in scores if scores[i])
    uids, weights = convert_weights_and_uids_for_emit(
        np.array(dest, dtype=np.int64), np.array([scores[i] for i in dest], dtype=float))
    require(list(uids) == dest and len(weights) == len(dest) and all(0 < v <= 65535 for v in weights)
            and uint(s["MinAllowedWeights"], n) and len(uids) >= s["MinAllowedWeights"]
            and uint(s["MaxWeightsLimit"], 65535)
            and max(weights)*65535 <= s["MaxWeightsLimit"]*sum(weights), "weight quantization or cap")
    return dict(netuid=s["netuid"], uids=list(uids), weights=list(weights),
                unearned_units=unearned, mapping=[{"slot":i, "uid":mapping[i],
                "units":scores[mapping[i]]} for i in (1, 2, 3)],
                cutoff_blocks=s["Tempo"]*s["ActivityCutoffFactorMilli"]//1000,
                submitted_weights=None, consensus=None, incentive=None, miner_payment=None)


def report(profile, s, ledger, reader, *, simulated):
    mapping = identities(profile, s)
    out = {"mode":"synthetic" if simulated else "read_only_projection",
           "netuid":s["netuid"], "height":s["height"], "block_hash":s.get("hash"),
           "registration_block":s["registered_at"], "signing_allowed":False,
           "pool_eligible":True, "pool_injection":None, "submitted":False,
           "mapped_slots":sorted(mapping), "validator_permit":s["ValidatorPermit"][0],
           "burn_rao":s["Burn"], "price_check":registration_check(s, MAX_BURN)}
    if simulated:
        out["unsigned_examples"] = chain.setup_checks(reader, profile, MAX_BURN)
    if len(mapping) < 4:
        return dict(out, stage="missing_miner", missing=[i for i in (1,2,3) if i not in mapping])
    if s["SubnetState"] == "Registered":
        require(s["FirstEmissionBlockNumber"] is None and s["SubtokenEnabled"] is False,
                "inconsistent lifecycle")
        return dict(out, stage="not_started")
    if s["ValidatorPermit"][0] is False:
        return dict(out, stage="waiting_for_permit")
    projection = preview(profile, s, ledger)
    sealed = chain.encrypt(s, projection)
    checked = chain.check_call(reader, "commit_timelocked_mechanism_weights", sealed)
    return dict(out, stage="unsigned_preview_only", projection=projection,
                ciphertext_bytes=len(sealed["commit"]), reveal_round=sealed["reveal_round"],
                encrypted_call=checked)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--simulate", action="store_true", help="synthetic identities, no network")
    action.add_argument("--inspect", action="store_true", help="public Finney testnet reads only")
    parser.add_argument("--netuid", type=int, required=True)
    parser.add_argument("--metadata", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--profile-sha256")
    parser.add_argument("--round", type=Path)
    parser.add_argument("--coordinator")
    args = parser.parse_args()
    check_sdk()
    chain.check_id(args.netuid)
    require(bool(args.round) == bool(args.coordinator), "round and trusted coordinator go together")
    ledger = source(args.round or EXAMPLE_ROUND, args.coordinator or EXAMPLE_COORDINATOR)
    if args.simulate:
        require(args.metadata and not args.profile and not args.profile_sha256, "simulation needs only metadata")
        reader = chain.codec(args.metadata.read_bytes())
        profile, state = example(args.netuid)
    else:
        require(args.profile and args.profile_sha256 and not args.metadata, "provide a pinned public profile")
        profile = chain.read_profile(args.profile, args.profile_sha256)
        state, reader = chain.observe(args.netuid, profile)
    out = report(profile, state, ledger, reader, simulated=args.simulate)
    out["application_round"] = ledger["round_id"]
    out["application_task"] = ledger["task_id"]
    out["sdk"] = "10.5.0"
    print(json.dumps(out, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
