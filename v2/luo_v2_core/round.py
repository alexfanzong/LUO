"""Replay a closed, coordinator-attested offline round from its frozen inputs."""

from .protocol import canonical, digest, receipt_time, replay_protocol
from .review import evaluate, freeze_sources
from .settlement import settle


def freeze_receipt(bundle):
    """The coordinator approves these inputs before accepting commitments."""
    return {
        "domain": "luo.offline.freeze.v2",
        "manifest_hash": digest(bundle["manifest"]),
        "roster_hash": digest(bundle["roster"]),
        "rubric_hash": digest(bundle["rubric"]),
        "baseline_hash": digest(bundle["baseline"]),
    }


def close_receipt(bundle):
    """The capture process attests the order, sender UIDs and arrival times."""
    return {
        "domain": "luo.offline.close.v2",
        "freeze_hash": digest(freeze_receipt(bundle)),
        "events_hash": digest(bundle["events"]),
        "closed_at": bundle["closed_at"],
    }


def run_round(bundle, coordinator_hotkey, verify_signature, validate, *, policies=None):
    """validate(name, record) raises ValueError on schema failure. No IO here."""
    manifest = bundle["manifest"]
    validate("task_manifest", manifest)
    for message, signature in (
        (freeze_receipt(bundle), bundle["freeze_signature"]),
        (close_receipt(bundle), bundle["close_signature"]),
    ):
        if not verify_signature(coordinator_hotkey, canonical(message), signature):
            raise ValueError("Invalid coordinator attestation: " + message["domain"])

    if not (receipt_time(manifest["cutoff_time"]) <= receipt_time(manifest["commit_deadline"])
            < receipt_time(manifest["reveal_deadline"]) <= receipt_time(bundle["closed_at"])):
        raise ValueError("Round closed before reveal deadline or invalid manifest clock")
    for event in bundle["events"]:
        if receipt_time(event["received_at"]) > receipt_time(bundle["closed_at"]):
            raise ValueError("Receipt after journal closed")
    if digest(bundle["baseline"]) != manifest["baseline_hash"]:
        raise ValueError("Frozen baseline hash mismatch")
    previous = bundle["baseline"]
    if previous == {"genesis": True}:
        previous = None
    else:
        validate("knowledge_ledger", previous)

    roster = {}
    for member in bundle["roster"]:
        uid, key = member["uid"], member["hotkey"]
        if type(uid) is not int or not 0 <= uid <= 65535 or uid in roster:
            raise ValueError("Invalid or repeated UID")
        if not isinstance(key, str) or not key or key in roster.values() or key == coordinator_hotkey:
            raise ValueError("Invalid, shared or coordinator miner key")
        roster[uid] = key

    sources = {name: value.encode("utf-8") for name, value in bundle["sources"].items()}
    index = freeze_sources(manifest, sources)
    accepted, gates, audit = replay_protocol(manifest, roster, bundle["events"], verify_signature)
    reviewed = []
    for uid, contribution in accepted:
        try:
            validate("contribution", contribution)
        except ValueError:
            audit.append({"phase": "structure", "uid": uid, "miner_hotkey": roster[uid],
                          "contribution_id": contribution["contribution_id"], "reason": "invalid_schema"})
            continue
        verdict, rule = evaluate(manifest, uid, contribution, index, bundle["rubric"])
        validate("verification", verdict)
        reviewed.append((uid, contribution, verdict, rule))
    result = settle(manifest, roster, reviewed, gates, previous, policies=policies)
    for record in result["verifications"]:
        validate("verification", record)
    for name in ("knowledge_ledger", "contribution_ledger", "map_packet"):
        validate(name, result[name])
    if digest(result["knowledge_ledger"]) != result["map_packet"]["ledger_hash"]:
        raise ValueError("Output knowledge ledger hash mismatch")
    return {**result, "audit": audit, "freeze_receipt": freeze_receipt(bundle),
            "close_receipt": close_receipt(bundle)}
