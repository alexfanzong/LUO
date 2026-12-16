"""Inputs and provenance for the three- or four-miner local benchmark."""
from offline import validate, verify_ed25519
from luo_v2_core.protocol import canonical, digest, replay_protocol
from luo_v2_core.semantic import reading_message


def local_ports(ports, *, count=3):
    if count not in (3,4):
        raise ValueError("Only three or four miners supported")
    if ports is None:
        return (0,)*count  # Let the OS bind separate ephemeral ports.
    ports = tuple(ports)
    if (len(ports) != count or any(type(port) is not int or not 1024 < port < 65535 for port in ports)
            or len(set(ports)) != count):
        raise ValueError(f"Specify {count} distinct local miner ports from 1025 to 65534")
    return ports


def miner_inputs(source, *, all_items, count=3):
    """Extract the actual opened payloads from a verified Ed25519 fixture."""
    roster = {m["uid"]: m["hotkey"] for m in source["roster"]}
    if (count not in (3,4) or len(source["roster"])!=count or set(roster)!=set(range(1,count+1))
            or any(type(i) is not int for i in roster) or len(set(roster.values()))!=count):
        raise ValueError("Fixture requires contiguous distinct miner UIDs from 1")
    reveals, gates, audit = replay_protocol(source["manifest"], roster, source["events"], verify_ed25519)
    if (any(gates.values()) or len(audit) != 2 * len(reveals)
            or any(a["reason"] not in ("committed", "revealed") for a in audit)):
        raise ValueError("Rehearsal requires complete valid source commit/reveal pairs")
    examples = {uid: {} for uid in roster}
    for uid, item in reveals:
        validate("contribution", item)
        if all_items or not examples[uid]:
            examples[uid][item["contribution_id"]] = item
    if not all(examples.values()):
        raise ValueError("Each miner needs a source contribution")
    return examples


def verify_fixture_reveal(bundle, uid, message, original):
    """Only the round ID may change; fixture meaning and evidence stay frozen."""
    expected = dict(original, round_id=bundle["manifest"]["round_id"])
    if (message["uid"] != uid or message["contribution_id"] != original["contribution_id"]
            or canonical(message["contribution"]) != canonical(expected)):
        raise ValueError("Revealed evidence or claim differs from authenticated fixture")


def fixture_readings(source, bundle, examples, reviewer, sign):
    """Rebind original signed decisions to the same revealed text, never rejudge it."""
    original_review = source["semantic_reviewer"]
    if original_review["policy_version"] != bundle["semantic_reviewer"]["policy_version"]:
        raise ValueError("Fixture semantic policy changed")
    for field in ("sources", "rubric", "baseline"):
        if canonical(bundle[field]) != canonical(source[field]):
            raise ValueError(f"Fixture {field} changed")
    clock_fields = {"round_id", "commit_deadline", "reveal_deadline"}
    if ({k:v for k,v in bundle["manifest"].items() if k not in clock_fields}
            != {k:v for k,v in source["manifest"].items() if k not in clock_fields}):
        raise ValueError("Fixture manifest context changed")
    received = {(e["received_uid"], e["message"]["contribution_id"]): e["message"]
                for e in bundle["events"] if e["message"]["phase"] == "reveal"}
    receipts, provenance = [], []
    for old in source["semantic_receipts"]:
        decision = old["message"]
        uid, cid = decision["uid"], decision["contribution_id"]
        original = examples[uid][cid]
        expected_old = reading_message(source, uid, original, decision["verdict"], decision["facts"])
        if (canonical(decision) != canonical(expected_old)
                or not verify_ed25519(original_review["public_key"], canonical(decision), old["signature"])):
            raise ValueError("Fixture reading signature or original scope mismatch")
        live = received[uid, cid]
        verify_fixture_reveal(bundle, uid, live, original)
        new = reading_message(bundle, uid, live["contribution"], decision["verdict"], decision["facts"])
        receipt = {"message": new, "signature": sign(reviewer, new)}
        receipts.append(receipt)
        provenance.append({"uid": uid, "contribution_id": cid, "source_receipt_digest": digest(old),
                           "rehearsal_receipt_digest": digest(receipt)})
    return receipts, provenance
