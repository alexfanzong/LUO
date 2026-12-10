"""Offline source verification and adjudication against a versioned, trusted rubric."""

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
import re
from types import MappingProxyType
from typing import Mapping

from .semantic import facts_key


@dataclass(frozen=True)
class FrozenSource:
    authority: str
    text: str
    lines: tuple[str, ...]

    def region(self, locator):
        if locator == "document":
            return self.text
        line = re.fullmatch(r"line:([1-9][0-9]*)", locator)
        if not line:
            raise ValueError("unknown locator format")
        number = line[1]
        # Bound conversion even for a malformed, extremely long line number.
        if len(number) > len(str(len(self.lines))) or int(number) > len(self.lines):
            return None
        return self.lines[int(number) - 1]


@dataclass(frozen=True)
class EvidenceIndex:
    binding: str
    by_id: Mapping[str, FrozenSource]


def _identity(value):
    # Local index keys only. Protocol commitments use RFC 8785 in protocol.py.
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("ascii")).hexdigest()


def _source_binding(manifest):
    return _identity([manifest["task_id"], manifest["round_id"], manifest["source_manifest"]])


def freeze_sources(manifest, sources):
    """Verify exact UTF-8 bytes once. Missing or changed coordinator inputs abort the round."""
    frozen = {}
    for entry in manifest["source_manifest"]:
        sid = entry["source_id"]
        if sid in frozen:
            raise ValueError(f"duplicate source ID: {sid}")
        raw = sources.get(sid)
        if not isinstance(raw, bytes) or sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"frozen source missing or digest mismatch: {sid}")
        authority = entry["authority"]
        if authority not in ("official", "secondary"):
            raise ValueError(f"invalid source authority: {sid}")
        text = raw.decode("utf-8", errors="strict")
        frozen[sid] = FrozenSource(authority, text, tuple(text.split("\n")))
    if set(sources) != set(frozen):
        raise ValueError("source bundle differs from the manifest")
    return EvidenceIndex(_source_binding(manifest), MappingProxyType(frozen))


def _span_key(span):
    return span["source_id"], span["locator"], span["quote"]


def _inspect(contribution, index):
    """Return refutable claims separately from material the frozen corpus cannot establish."""
    false = set()
    missing = set()
    official = False
    refs = set(contribution["source_refs"])
    cited = set()
    for span in contribution["evidence_spans"]:
        sid, locator, quote = _span_key(span)
        cited.add(sid)
        if sid not in refs:
            missing.add(f"Declare the source reference for {sid}.")
        source = index.by_id.get(sid)
        if source is None:
            missing.add(f"Source {sid} is outside the frozen corpus.")
            continue
        try:
            region = source.region(locator)
        except ValueError:
            missing.add(f"Provide a resolvable frozen locator for {sid}.")
            continue
        if not quote.strip() or region is None or quote not in region:
            false.add(f"Exact quotation absent at {sid} / {locator}.")
        elif source.authority == "official":
            official = True
    missing.update(f"Supply a frozen passage for {sid}." for sid in refs - cited)
    if not official:
        missing.add("Supply an official frozen passage and its exact locator.")
    return sorted(false), sorted(missing)


def _adjudication(rule):
    """A trusted positive rule fixes both the attribution class and the funding source."""
    kind, pool = rule["value_kind"], rule["budget_pool"]
    allowed_pools = {
        "discovery": ("group", "upgrade_reserve"),
        "evidence_upgrade": ("upgrade_reserve",),
        "confirmation": ("confirmation",),
    }
    if pool not in allowed_pools.get(kind, ()):
        raise ValueError("invalid rubric value kind or budget pool")
    if kind == "confirmation":
        commissioned = rule.get("commissioned_uids")
        if not isinstance(commissioned, list) or any(type(uid) is not int or uid < 0 for uid in commissioned):
            raise ValueError("confirmation rule requires commissioned_uids")
    if not rule.get("condition_group_id") or not rule.get("finding_id"):
        raise ValueError("accepted rule requires condition_group_id and finding_id")


def evaluate(manifest, uid, contribution, sources_index, rubric, *, reading=None):
    """Evaluate a schema-validated submission. Caller supplies the authenticated UID."""
    if type(uid) is not int or not 0 <= uid <= 65535:
        raise ValueError("invalid UID")
    if sources_index.binding != _source_binding(manifest):
        raise ValueError("evidence index belongs to a different manifest")
    task, round_id = manifest["task_id"], manifest["round_id"]
    if (contribution["task_id"], contribution["round_id"]) != (task, round_id):
        raise ValueError("contribution belongs to a different task or round")
    if rubric["version"] != manifest["rubric_version"]:
        raise ValueError("rubric version mismatch")
    cid = contribution["contribution_id"]
    record = {
        "schema_version": "luo.verification.v2", "task_id": task, "round_id": round_id,
        "verification_id": "v-" + _identity([task, round_id, uid, cid]), "contribution_id": cid,
        "source_status": "unchecked", "support_relation": "unchecked", "outcome": "rejected",
        "verification_tier": "mechanical", "condition_group_id": None, "value_kind": None,
        "attribution_share": 0, "gate_reasons": [], "reasons": [], "missing_evidence": [],
    }
    if contribution["proposition"] in rubric.get("trap_propositions", ()):
        record.update(reasons=["Matched a frozen integrity control."], gate_reasons=["canary_trap"])
        return record, None
    false, missing = _inspect(contribution, sources_index)
    if false:
        record.update(source_status="false_citation", reasons=false)
        return record, None
    if missing:
        record.update(source_status="insufficient", support_relation="unresolved",
                      outcome="pending_evidence", verification_tier="unresolved",
                      missing_evidence=missing, reasons=["Verification needs additional evidence."])
        return record, None

    record["source_status"] = "verified"
    # The complete reviewed evidence set and action must match. Reordering is immaterial.
    spans = frozenset(map(_span_key, contribution["evidence_spans"]))
    candidates = [
        rule for rule in rubric["rules"]
        if all(rule[field] == contribution[field] for field in ("target_claim_id", "kind"))
        and frozenset(map(_span_key, rule["evidence_spans"])) == spans
    ]
    if "claim_facts" in contribution:
        candidates = [rule for rule in candidates if "claim_facts" in rule]
        matches = []
        if reading is not None:
            if reading["verdict"] == "unsupported":
                record.update(verification_tier="semantic_reviewed", support_relation="unsupported",
                              reasons=["The signed reading found the prose unsupported by its cited evidence."])
                return record, None
            if reading["verdict"] == "mapped":
                stated = facts_key(contribution["claim_facts"])
                if stated != facts_key(reading["facts"]):
                    record.update(verification_tier="semantic_reviewed", support_relation="unresolved",
                                  reasons=["The signed reading of the prose conflicts with the submitted facts."])
                    return record, None
                matches = [rule for rule in candidates if facts_key(rule["claim_facts"]) == stated]
    else:
        matches = [rule for rule in candidates if "claim_facts" not in rule
                   and rule["proposition"] == contribution["proposition"]]
    if len(matches) > 1:
        raise ValueError("ambiguous rubric contains multiple rules for one evidence set")
    if not matches:
        record.update(verification_tier="unresolved", support_relation="unresolved", outcome="disputed",
                      reasons=["The frozen rubric has no reviewed relation for this claim and evidence."])
        return record, None
    rule = matches[0]
    relation = rule["support_relation"]
    record.update(support_relation=relation, verification_tier="semantic_reviewed")
    if relation == "unsupported":
        record["reasons"] = ["The cited text is genuine; the reviewed evidence does not support this claim."]
        return record, None
    if relation not in ("supports", "contradicts", "conditional"):
        raise ValueError("invalid reviewed support relation")
    if "claim_facts" in rule and not (isinstance(rule.get("canonical_proposition"), str)
                                         and rule["canonical_proposition"].strip()):
        raise ValueError("Structured rule requires a reviewed canonical proposition")
    _adjudication(rule)
    if rule["value_kind"] == "confirmation" and uid not in rule["commissioned_uids"]:
        record["reasons"] = ["This UID was not commissioned for confirmation credit."]
        return record, None
    record.update(condition_group_id=rule["condition_group_id"], value_kind=rule["value_kind"],
                  outcome="accepted", reasons=["Claim and frozen evidence match a reviewed rubric entry."])
    return record, deepcopy(rule)
