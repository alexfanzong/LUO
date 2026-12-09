"""Settle one reviewed, frozen benchmark round in integer budget units."""

from collections import defaultdict
from copy import deepcopy

from .protocol import digest


def equal_split(units, recipients):
    """Assign integer remainder units to the lowest stable recipient keys."""
    recipients = sorted(recipients)
    if not recipients:
        return {}
    base, remainder = divmod(units, len(recipients))
    return {key: base + int(index < remainder) for index, key in enumerate(recipients)}


def _allocate(policy, units, recipients):
    """A configured policy may withhold units but cannot expand a budget or roster."""
    keys = sorted(recipients)
    amounts = policy(units, tuple(keys))
    if set(amounts) != set(keys) or any(type(n) is not int or n < 0 for n in amounts.values()):
        raise ValueError("invalid policy recipients or integer allocations")
    if sum(amounts.values()) > units:
        raise ValueError("allocation exceeds budget")
    return amounts


def _read_caps(budget):
    groups = {}
    for item in budget["group_caps"]:
        group = item["condition_group_id"]
        if group in groups:
            raise ValueError("duplicate budget group")
        groups[group] = item["units"]
    pools = {"upgrade_reserve": budget["upgrade_reserve_units"],
             "confirmation": budget["confirmation_cap_units"]}
    units = [*groups.values(), *pools.values()]
    total = budget["total_units"]
    if type(total) is not int or not 0 < total <= 2**53 - 1:
        raise ValueError("invalid total budget")
    if any(type(n) is not int or n < 0 for n in units) or sum(units) > total:
        raise ValueError("invalid or overcommitted round budget")
    return groups, pools


def _mark_duplicate(verification, reason):
    verification.update(outcome="duplicate", value_kind=None, attribution_share=0,
                        reasons=[reason])


def settle(manifest, roster, reviewed, gates, previous=None, *, policies=None):
    """Pure settlement. A previous knowledge snapshot is pinned by the new baseline.

    The review input consists of (uid, contribution, verification, trusted rule) rows.
    The pipeline validates wire schemas and authenticates the UID before this step.
    A rule identifies one stable atomic finding and its policy-controlled pool.
    """
    task, round_id = manifest["task_id"], manifest["round_id"]
    scope = {"task_id": task, "round_id": round_id}
    def document(kind):
        return {"schema_version": f"luo.{kind}.v2", **scope}

    registry = {"equal-cap-1": equal_split, **(policies or {})}
    if manifest["policy_version"] not in registry:
        raise ValueError("unknown settlement policy")
    policy = registry[manifest["policy_version"]]
    group_caps, pool_caps = _read_caps(manifest["budget_weights"])
    if set(gates) - roster.keys() or len(set(roster.values())) != len(roster):
        raise ValueError("invalid roster or gate UID")
    # A violation may arrive after another item from the same miner.
    # Consume iterables once and collect every gate before admitting any finding.
    ordered = sorted(reviewed, key=lambda row: (row[0], row[2]["verification_id"]))
    gate_reasons = {uid: set(gates.get(uid, [])) for uid in roster}
    for uid, _, decision, _ in ordered:
        if uid not in roster:
            raise ValueError("unknown review UID")
        gate_reasons[uid].update(decision["gate_reasons"])
    rows = {
        uid: {"uid": uid, "round_gate": int(not gate_reasons[uid]),
              "gate_reasons": sorted(gate_reasons[uid]),
              "credits": [], "contribution_units": 0}
        for uid in sorted(roster)
    }
    if previous is not None:
        if (previous["schema_version"] != "luo.knowledge_ledger.v2"
                or previous["task_id"] != task or previous["round_id"] == round_id
                or digest(previous) != manifest["baseline_hash"]):
            raise ValueError("previous knowledge snapshot does not match the frozen round")
    old_findings = {f["finding_id"]: f for f in (previous or {}).get("findings", [])}
    if len(old_findings) != len((previous or {}).get("findings", [])):
        raise ValueError("duplicate finding in baseline")
    findings = deepcopy(old_findings)
    branches = defaultdict(set)
    for b in (previous or {}).get("divergence_branches", []):
        branches[b["condition"]].update(b["finding_ids"])
    gaps = {}
    for gap in (previous or {}).get("unresolved_gaps", []):
        if "round_id" not in gap or "uid" not in gap:
            raise ValueError("Historical gap has no owner or round; rebuild from its signed journal")
        key = (gap["round_id"], gap["uid"], gap["contribution_id"])
        if key in gaps:
            raise ValueError("duplicate gap identity in baseline")
        gaps[key] = deepcopy(gap)
    official_sources = {s["source_id"] for s in manifest["source_manifest"] if s["authority"] == "official"}
    known = set(manifest["known_issues"])
    verifications = {}
    submissions = set()
    claimed = set()
    # pool -> condition group -> uid -> distinct verification records
    buckets = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for uid, contribution, decision, rule in ordered:
        v = deepcopy(decision)
        vid, cid = v["verification_id"], contribution["contribution_id"]
        if (uid not in rows or vid in verifications or (uid, cid) in submissions
                or v["contribution_id"] != cid
                or any(doc[k] != val for doc in (v, contribution) for k, val in scope.items())):
            raise ValueError("duplicate or mismatched review identity")
        submissions.add((uid, cid))
        verifications[vid] = v
        if v["outcome"] in {"pending_evidence", "disputed"}:
            key = (round_id, uid, cid)
            if key in gaps:
                raise ValueError("gap identity already present in frozen baseline")
            gaps[key] = {"round_id": round_id, "uid": uid, "contribution_id": cid,
                         "missing_evidence": sorted(set(v["missing_evidence"] or v["reasons"]))}
        if rows[uid]["round_gate"] == 0:
            v["attribution_share"] = 0
            if v["outcome"] == "accepted":
                v.update(outcome="rejected", value_kind=None, gate_reasons=rows[uid]["gate_reasons"].copy(),
                         reasons=[*v["reasons"], "Excluded from findings and settlement by round gate."])
            continue
        if v["outcome"] != "accepted":
            continue
        if rule is None or v["source_status"] != "verified" or v["verification_tier"] != "semantic_reviewed":
            raise ValueError("accepted verification requires a reviewed source rule")
        group, fid = rule["condition_group_id"], rule["finding_id"]
        pool, value = rule["budget_pool"], rule["value_kind"]
        if (v["condition_group_id"] != group or v["value_kind"] != value
                or pool not in {"group", "upgrade_reserve", "confirmation"}
                or (pool == "confirmation") != (value == "confirmation")):
            raise ValueError("review conflicts with funding rule")
        if pool == "group" and group not in group_caps:
            raise ValueError("finding has no frozen group budget")
        sources = sorted(set(contribution["source_refs"]))
        if not sources:
            raise ValueError("accepted finding needs a source")
        fact = findings.get(fid)
        if fact and (fact["condition_group_id"] != group
                     or fact["target_claim_id"] != contribution["target_claim_id"]):
            raise ValueError("inconsistent identity for finding")
        if fid in old_findings or fid in known:
            new_sources = (set(sources) & official_sources) - set(old_findings.get(fid, {}).get("source_refs", []))
            if value == "discovery" or (value == "evidence_upgrade" and not new_sources):
                _mark_duplicate(v, "Condition already settled in the frozen baseline.")
                continue
        if (uid, fid) in claimed:
            _mark_duplicate(v, "Same UID already supplied this finding in this round.")
            continue
        claimed.add((uid, fid))
        if fact is None:
            fact = {"finding_id": fid, "condition_group_id": group,
                    "target_claim_id": contribution["target_claim_id"],
                    "proposition": rule.get("canonical_proposition", contribution["proposition"]),
                    "verification_ids": [], "source_refs": []}
            findings[fid] = fact
        fact["source_refs"] = sorted(set(fact["source_refs"]).union(sources))
        fact["verification_ids"] = sorted(set(fact["verification_ids"]).union([vid]))
        if rule.get("branch_condition"):
            branches[rule["branch_condition"]].add(fid)
        buckets[pool][group][uid].append(vid)

    # A group's main cap is fixed. Reserve pools are shared across eligible groups
    # before attribution within a group; submissions cannot multiply a pool.
    group_budget = defaultdict(int)
    for pool, groups in sorted(buckets.items()):
        if pool == "group":
            amounts = {group: group_caps[group] for group in groups}
        else:
            amounts = _allocate(policy, pool_caps[pool], groups)
        for group, per_uid in sorted(groups.items()):
            group_budget[group] += amounts[group]
            for uid, units in _allocate(policy, amounts[group], per_uid).items():
                for vid, credit in _allocate(policy, units, per_uid[uid]).items():
                    rows[uid]["credits"].append({"verification_id": vid, "units": credit,
                                                "condition_group_id": group, "budget_pool": pool,
                                                "value_kind": verifications[vid]["value_kind"]})

    total = manifest["budget_weights"]["total_units"]
    earned = 0
    for row in rows.values():
        row["credits"].sort(key=lambda c: c["verification_id"])
        row["contribution_units"] = sum(c["units"] for c in row["credits"])
        earned += row["contribution_units"]
        for credit in row["credits"]:
            cap = group_budget[credit["condition_group_id"]]
            verifications[credit["verification_id"]]["attribution_share"] = credit["units"] / cap if cap else 0
    if earned > total:
        raise ValueError("round exceeds frozen total")
    branch_list = [{"condition": k, "finding_ids": sorted(v)} for k, v in sorted(branches.items())]
    gap_list = [gaps[key] for key in sorted(gaps)]
    snapshot_id = digest(scope)
    knowledge = {**document("knowledge_ledger"), "ledger_id": f"k-{snapshot_id}",
                 "baseline_hash": manifest["baseline_hash"],
                 "findings": [findings[fid] for fid in sorted(findings)],
                 "divergence_branches": branch_list, "unresolved_gaps": gap_list}
    ledger = {**document("contribution_ledger"), "ledger_id": f"c-{snapshot_id}",
              "policy_version": manifest["policy_version"], "total_units": total,
              "unearned_units": total - earned, "miners": list(rows.values())}
    packet = {**document("map_packet"), "packet_id": f"p-{snapshot_id}",
              "accepted_findings": sorted(findings), "divergence_branches": deepcopy(branch_list),
              "unresolved_gaps": deepcopy(gap_list), "ledger_hash": digest(knowledge),
              "downstream_constraints": []}
    return {"knowledge_ledger": knowledge, "contribution_ledger": ledger, "map_packet": packet,
            "verifications": [verifications[k] for k in sorted(verifications)]}
