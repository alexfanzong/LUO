"""Signed, bounded readings of miner prose; independent of wallets and model providers."""
import re

from .protocol import canonical, digest


_TOKEN = re.compile(r"[a-z][a-z0-9_]{0,63}")


def facts_key(facts):
    """Normalize the order of conjunctive conditions, preserving every qualifier."""
    if not isinstance(facts, dict) or set(facts) != {"subject", "action", "modality", "conditions"}:
        raise ValueError("Invalid claim facts")
    conditions = facts["conditions"]
    if not isinstance(conditions, list) or len(conditions) > 32:
        raise ValueError("Invalid claim conditions")
    tokens = [facts["subject"], facts["action"], *conditions]
    if not all(isinstance(token, str) and _TOKEN.fullmatch(token) for token in tokens):
        raise ValueError("Invalid claim token")
    if facts["modality"] not in ("permitted", "required", "prohibited") or len(conditions) != len(set(conditions)):
        raise ValueError("Invalid claim modality or repeated condition")
    return facts["subject"], facts["action"], facts["modality"], tuple(sorted(conditions))


def reading_message(bundle, uid, contribution, verdict, facts):
    """Message to sign AFTER independent reading of this revealed contribution."""
    reviewer = bundle["semantic_reviewer"]
    if verdict == "mapped":
        facts_key(facts)
    elif verdict not in ("unsupported", "unresolved") or facts is not None:
        raise ValueError("Invalid semantic verdict or facts")
    return {
        "domain": "luo.semantic.reading.v1",
        "reviewer": reviewer["public_key"],
        "policy_version": reviewer["policy_version"],
        "task_id": bundle["manifest"]["task_id"],
        "round_id": bundle["manifest"]["round_id"],
        "manifest_hash": digest(bundle["manifest"]),
        "rubric_hash": digest(bundle["rubric"]),
        "roster_hash": digest(bundle["roster"]),
        "uid": uid,
        "contribution_id": contribution["contribution_id"],
        "contribution_hash": digest(contribution),
        "verdict": verdict,
        "facts": facts,
    }


def verified_readings(bundle, coordinator, roster, reveals, verify):
    """Check receipts against the frozen authority and actually opened payloads."""
    if "semantic_reviewer" not in bundle:
        if "semantic_receipts" in bundle or any("claim_facts" in r for r in bundle["rubric"]["rules"]):
            raise ValueError("Semantic adjudication requires a frozen reviewer")
        return {}
    reviewer = bundle["semantic_reviewer"]
    if not isinstance(reviewer, dict) or set(reviewer) != {"public_key", "policy_version"}:
        raise ValueError("Invalid semantic reviewer configuration")
    key = reviewer["public_key"]
    if (not isinstance(key, str) or not key or reviewer["policy_version"] != "bounded-reading-v1"
            or key == coordinator or key in roster.values()):
        raise ValueError("Invalid semantic policy or reviewer identity")
    receipts = bundle.get("semantic_receipts", [])
    if not isinstance(receipts, list):
        raise ValueError("Invalid semantic receipt collection")
    payloads = {(uid, c["contribution_id"]): c for uid, c in reveals}
    verified = {}
    for receipt in receipts:
        if not isinstance(receipt, dict) or set(receipt) != {"message", "signature"}:
            raise ValueError("Malformed semantic receipt")
        msg = receipt["message"]
        if (not isinstance(msg, dict) or type(msg.get("uid")) is not int
                or not isinstance(msg.get("contribution_id"), str)):
            raise ValueError("Malformed semantic reading")
        identifier = msg["uid"], msg["contribution_id"]
        contribution = payloads.get(identifier)
        if contribution is None or "claim_facts" not in contribution or identifier in verified:
            raise ValueError("Unknown or repeated semantic receipt")
        expected = reading_message(bundle, identifier[0], contribution, msg.get("verdict"), msg.get("facts"))
        if canonical(msg) != canonical(expected) or not verify(key, canonical(msg), receipt["signature"]):
            raise ValueError("Invalid semantic receipt signature or scope")
        verified[identifier] = receipt
    return verified
