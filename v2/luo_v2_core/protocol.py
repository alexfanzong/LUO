"""Offline replay of a coordinator's ordered, authenticated receipt log.

The transport supplies received_uid and received_at; miners sign only message.
verify_signature(hotkey, message_bytes, signature) must authenticate that exact
hotkey. A live adapter must freeze the roster, manifest and receipt log, and
reject duplicate JSON member names at its decoding boundary.
"""

from collections import Counter
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import math
import re
import secrets


_HASH = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_TIMESTAMP = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)")
_SCOPE = ("task_id", "round_id", "baseline_hash")
_COMMON = {*_SCOPE, "manifest_hash", "phase", "miner_hotkey", "uid", "contribution_id"}


def _number(value):
    if not math.isfinite(value):
        raise ValueError("nonfinite_number")
    if value == 0:
        return "0"
    # CPython repr yields shortest round-tripping binary64 digits. Apply
    # ECMAScript's fixed/scientific thresholds and exponent formatting.
    shortest = repr(value)
    if 1e-6 <= abs(value) < 1e21:
        fixed = format(Decimal(shortest), "f")
        return fixed.rstrip("0").rstrip(".") if "." in fixed else fixed
    significand, exponent = shortest.split("e")
    return f"{significand}e{int(exponent):+d}"


def _serialize(value):
    if value is None or type(value) in (str, bool):
        return json.dumps(value, ensure_ascii=False)
    if type(value) is int:
        if abs(value) > 2**53 - 1:
            raise ValueError("unsafe_integer")
        return str(value)
    if type(value) is float:
        return _number(value)
    if type(value) is list:
        return "[" + ",".join(map(_serialize, value)) + "]"
    if type(value) is dict:
        if not all(type(key) is str for key in value):
            raise ValueError("nonstring_member")
        keys = sorted(value, key=lambda key: key.encode("utf-16be"))
        return "{" + ",".join(_serialize(key) + ":" + _serialize(value[key]) for key in keys) + "}"
    raise ValueError("not_json")


def canonical(value):
    """RFC 8785 UTF-8 encoding for decoded I-JSON values."""
    return _serialize(value).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def new_salt():
    return secrets.token_hex(32)


def commitment(manifest, hotkey, salt, contribution):
    if not isinstance(salt, str) or not _HASH.fullmatch(salt):
        raise ValueError("invalid_salt")
    envelope = {key: manifest[key] for key in _SCOPE}
    envelope.update(version="luo.commitment.v2", miner_hotkey=hotkey,
                    salt=salt, contribution=contribution)
    return digest(envelope)


def receipt_time(text):
    # Keep arbitrary fractional seconds from the schema. datetime alone drops
    # digits after microseconds, which would incorrectly admit a late reveal.
    match = _TIMESTAMP.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError("invalid_receipt_time")
    whole, fraction, offset = match.groups()
    return (datetime.fromisoformat(whole + offset), Fraction(fraction or 0))


def replay_protocol(manifest, roster, events, verify_signature, *,
                    max_submissions=128, max_message_bytes=65536):
    """Return opened payloads, per-UID gate reasons, and a UID/hotkey audit.

    Commit at or before its deadline. Reveal strictly after commit closes and
    at or before its own deadline. Replaying the whole immutable log is pure.
    Only authenticated same-round replay/tampering can trigger a miner gate.
    """
    if not callable(verify_signature):
        raise ValueError("missing_signature_verifier")
    if any(type(n) is not int or n <= 0 for n in (max_submissions, max_message_bytes)):
        raise ValueError("invalid_protocol_limits")
    for uid, hotkey in roster.items():
        if type(uid) is not int or not 0 <= uid <= 65535 or not isinstance(hotkey, str) or not hotkey:
            raise ValueError("invalid_roster")
    if len(roster) != len(set(roster.values())):
        raise ValueError("ambiguous_roster")
    manifest_hash = digest(manifest)
    commit_end = receipt_time(manifest["commit_deadline"])
    reveal_end = receipt_time(manifest["reveal_deadline"])
    if commit_end >= reveal_end:
        raise ValueError("invalid_windows")
    accepted, audit = [], []
    gates = {uid: [] for uid in roster}
    commits, opened, counts = {}, set(), Counter()
    last_time = None

    def apply(message, signature, uid, now):
        if type(uid) is not int or uid not in roster:
            return "unknown_sender"
        if not isinstance(message, dict) or type(message.get("uid")) is not int:
            return "malformed_message"
        hotkey = roster[uid]
        if message["uid"] != uid or message.get("miner_hotkey") != hotkey:
            return "identity_mismatch"
        phase = message.get("phase")
        if phase == "commit":
            expected = _COMMON | {"commitment"}
        elif phase == "reveal":
            expected = _COMMON | {"contribution", "salt"}
        else:
            return "unknown_phase"
        if message.keys() != expected or not isinstance(signature, str):
            return "malformed_message"
        item_id = message["contribution_id"]
        if not isinstance(item_id, str) or not _ID.fullmatch(item_id):
            return "invalid_contribution_id"
        if any(message[k] != manifest[k] for k in _SCOPE) or message["manifest_hash"] != manifest_hash:
            return "wrong_round_context"
        try:
            encoded = canonical(message)
        except (ValueError, RecursionError):
            return "invalid_json"
        if len(encoded) > max_message_bytes:
            return "message_too_large"
        if verify_signature(hotkey, encoded, signature) is not True:
            return "invalid_signature"
        key = (uid, item_id)
        if phase == "commit":
            if now > commit_end:
                return "late_commit"
            claimed = message["commitment"]
            if not isinstance(claimed, str) or not _HASH.fullmatch(claimed):
                return "invalid_commitment"
            if key in commits:
                return "replay" if commits[key] == claimed else "conflicting_commit"
            if counts[uid] >= max_submissions:
                return "submission_limit"
            commits[key] = claimed
            counts[uid] += 1
            return "committed"
        if now <= commit_end:
            return "early_reveal"
        if now > reveal_end:
            return "late_reveal"
        if key not in commits:
            return "no_commitment"
        if key in opened:
            return "replay"
        payload = message["contribution"]
        if not isinstance(payload, dict) or any(payload.get(k) != message[k] for k in ("task_id", "round_id", "contribution_id")):
            return "payload_binding_mismatch"
        try:
            computed = commitment(manifest, hotkey, message["salt"], payload)
        except ValueError:
            return "invalid_salt"
        if computed != commits[key]:
            return "commitment_mismatch"
        opened.add(key)
        accepted.append((uid, deepcopy(payload)))
        return "revealed"

    for sequence, event in enumerate(events):
        now = receipt_time(event["received_at"])
        if last_time is not None and now < last_time:
            raise ValueError("unordered_trusted_receipts")
        last_time = now
        uid, message = event["received_uid"], event.get("message")
        reason = apply(message, event.get("signature"), uid, now)
        if reason in {"replay", "conflicting_commit", "payload_binding_mismatch", "commitment_mismatch", "invalid_salt"}:
            if reason not in gates[uid]:
                gates[uid].append(reason)
        fields = message if isinstance(message, dict) else {}
        entry = dict(sequence=sequence, received_at=event["received_at"], uid=uid,
                     miner_hotkey=roster.get(uid) if type(uid) is int else None,
                     phase=fields.get("phase"), contribution_id=fields.get("contribution_id"),
                     reason=reason, manifest_hash=manifest_hash)
        if reason == "committed":
            entry["commitment"] = fields["commitment"]
        if reason == "revealed":
            entry["commitment"] = commits[uid, fields["contribution_id"]]
        audit.append(entry)
    return accepted, gates, audit
