"""Compare signed fixture and local run, then model a read-only 525 UID projection."""
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from luo_v2_core.protocol import canonical, digest
from luo_v2_core.round import run_round
from offline import read_json, unique_keys, validate, verify_ed25519


def load_reference(draft_path, expected_path, trusted_key):
    bundle, expected = read_json(draft_path), read_json(expected_path)
    if trusted_key != expected["coordinator_public"]:
        raise ValueError("Draft coordinator differs from supplied trust anchor")
    reference = run_round(bundle, trusted_key, verify_ed25519, validate)
    if canonical(reference) != canonical(expected["result"]):
        raise ValueError("Draft replay differs from supplied expected result")
    return bundle, reference


def business_result(result, baseline=None):
    """Compare economic outcomes and provenance independent of new timestamps/round IDs."""
    ledger = result["contribution_ledger"]
    task, round_id = ledger["task_id"], ledger["round_id"]
    # This is the current ASCII wire-ID domain used by review._identity.
    references = {
        "v-" + digest([task, round_id, row["uid"], row["contribution_id"]]):
        (row["uid"], row["contribution_id"])
        for row in result["audit"] if row["phase"] == "reveal" and row["reason"] == "revealed"
    }
    def stable_verification(record):
        row = dict(record)
        uid, cid = references[row.pop("verification_id")]
        if cid != row["contribution_id"]:
            raise ValueError("Verification identity differs from revealed identity")
        row.pop("round_id")
        return dict(row, uid=uid)

    miners = deepcopy(ledger["miners"])
    for miner in miners:
        for credit in miner["credits"]:
            uid, cid = references[credit.pop("verification_id")]
            if uid != miner["uid"]:
                raise ValueError("Credit bound to another miner")
            credit["contribution_id"] = cid
        miner["credits"].sort(key=canonical)

    knowledge = result["knowledge_ledger"]
    findings = deepcopy(knowledge["findings"])
    historical = {}
    if baseline and "findings" in baseline:
        if digest(baseline) != knowledge["baseline_hash"] or baseline["task_id"] != task:
            raise ValueError("Wrong prior knowledge snapshot")
        historical = {item["finding_id"]: set(item["verification_ids"]) for item in baseline["findings"]}
        if not historical.keys() <= {item["finding_id"] for item in findings}:
            raise ValueError("Historical finding disappeared")
    for finding in findings:
        prior = historical.get(finding["finding_id"], set())
        ids = set(finding.pop("verification_ids"))
        if not prior <= ids or not (ids - prior) <= references.keys():
            raise ValueError("Finding contains unbound or missing verification references")
        if prior:
            finding["prior_verification_ids"] = sorted(prior)
        finding["contributions"] = [list(pair) for pair in sorted(references[v] for v in ids - prior)]
    gaps = deepcopy(knowledge["unresolved_gaps"])
    for gap in gaps:
        if gap["round_id"] == round_id:
            gap["round_id"] = "{current}"
    packet = result["map_packet"]
    if packet["ledger_hash"] != digest(knowledge) or packet["unresolved_gaps"] != knowledge["unresolved_gaps"]:
        raise ValueError("Packet and ledger do not agree")
    return {
        "task_id": task, "policy_version": ledger["policy_version"],
        "total_units": ledger["total_units"], "unearned_units": ledger["unearned_units"],
        "miners": miners, "findings": findings, "accepted_findings": packet["accepted_findings"],
        "branches": packet["divergence_branches"], "gaps": gaps,
        "constraints": packet["downstream_constraints"],
        "verifications": sorted(map(stable_verification,result["verifications"]), key=canonical),
    }


def check_exchange(report, reference_bundle, ports):
    from .rehearsal import local_ports
    ports=local_ports(ports,count=len(ports))
    expected = Counter((e["received_uid"], e["message"]["phase"], e["message"]["contribution_id"])
                       for e in reference_bundle["events"])
    events = report["bundle"]["events"]
    observed = Counter((e["received_uid"], e["message"]["phase"], e["message"]["contribution_id"])
                       for e in events)
    if observed != expected or not expected:
        raise ValueError("Missing, duplicated or extra contributions in HTTP round")
    diagnostics = report["responses"]
    endpoint_pids = set()
    for uid, port in enumerate(ports, 1):
        replies = [row for row in diagnostics if row["uid"] == uid]
        if not replies or any(r["port"] != port or r["http_status"] != 200 for r in replies):
            raise ValueError("Response from unexpected port or bad HTTP status")
        pids = {r["pid"] for r in replies}
        if len(pids) != 1:
            raise ValueError("Miner changed process")
        endpoint_pids.update(pids)
    if (len(endpoint_pids) != len(ports) or report["validator_pid"] in endpoint_pids
            or {int(k):v for k,v in report["worker_exit_codes"].items()} != {i:0 for i in range(1,len(ports)+1)}
            or Counter((r["uid"],r["phase"],r["contribution_id"]) for r in diagnostics) != expected):
        raise ValueError("Process, receipt or shutdown evidence incomplete")


def ordinary_four(ledger):
    """Positive contributions only, with no Owner destination or invented payout."""
    from bittensor.utils.weight_utils import convert_weights_and_uids_for_emit
    import numpy as np
    scores={}
    for r in ledger["miners"]:
        uid,value=r["uid"],r["contribution_units"]
        if (type(uid) is not int or uid in scores or uid not in (1,2,3,4)
                or type(value) is not int or value<0 or r["round_gate"]!=1):
            raise ValueError("Invalid miner, gate or contribution")
        scores[uid]=value
    if (len(scores)!=4 or type(ledger["unearned_units"]) is not int or ledger["unearned_units"]<0
            or type(ledger["total_units"]) is not int or not sum(scores.values())
            or sum(scores.values()) + ledger["unearned_units"] != ledger["total_units"]):
        raise ValueError("Invalid or empty budget")
    ids=sorted(i for i in scores if scores[i])
    u,w=convert_weights_and_uids_for_emit(np.array(ids,dtype=np.int64),
                                           np.array([scores[i] for i in ids],dtype=float))
    if list(u)!=ids or len(w)!=len(ids) or any(not 0<v<=65535 for v in w):
        raise ValueError("Weight quantization removed a recipient")
    return list(u),list(w)


def project(ledger, snapshot, local_roster):
    from bittensor.utils.weight_utils import convert_weights_and_uids_for_emit
    import numpy as np

    rows = {r["uid"]:r for r in snapshot["roster"]}
    if (not {0,1,2,3}.issubset(rows) or snapshot["netuid"] != 525 or not snapshot["roster_matches_reference"]
            or snapshot["owner_uids"] != [0] or not rows[0]["validator_permit"]
            or not all(rows[i]["belongs_to_subnet_owner"] for i in (0,1,2,3))):
        raise ValueError("Blocked: registered UID, owner or validator binding changed")
    earned = {r["uid"]:r["contribution_units"] for r in ledger["miners"]}
    local = {r["uid"]:r["hotkey"] for r in local_roster}
    if set(earned) != {1,2,3} or set(local) != set(earned):
        raise ValueError("Unexpected benchmark miner roster")
    params = snapshot["subnet"]
    def encode(units):
        destinations = sorted(units)
        uids, values = convert_weights_and_uids_for_emit(
            np.array(destinations, dtype=np.int64), np.array([units[i] for i in destinations], dtype=float))
        total = sum(units.values())
        return {"uids":uids,"encoded_u16":values,
                "ideal_percent": {str(i): 100 * n / total if total else 0 for i, n in units.items()},
                "nonzero_count_ok":len(uids)>=params["MinAllowedWeights"],
                "max_share_ok":bool(values) and max(values)*65535 <= params["MaxWeightsLimit"]*sum(values)}
    unearned = ledger["unearned_units"]
    if sum(earned.values()) + unearned != ledger["total_units"]:
        raise ValueError("Budget not conserved")
    return {"mode":"dry-run / simulated UID mapping, never sign or submit",
            "netuid":525, "block":snapshot["height"],"block_hash":snapshot["finalized_hash"],
            "roster_digest":digest(snapshot["roster"]), "weight_sender_uid":0,
            "mapping":[{"uid":i,"local_test_key":local[i],"registered_public_key":rows[i]["public_hotkey"],
                        "application_units":earned[i]} for i in sorted(earned)],
            "unearned_units":unearned,"earned_only":encode(earned),
            "owner_allocation_experiment_only":encode({**earned,0:unearned}),
            "submitted_weights":None,"consensus_weights":None,"actual_incentive":None}


def save(path, data):
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")


def dry_run(args):
    from .roster import fetch_roster_525
    from .sr25519 import replay_report

    from .rehearsal import local_ports
    local_ports(args.ports,count=len(args.ports))
    draft, reference = load_reference(args.draft, args.expected, args.coordinator)
    directory = args.output_dir.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    phase = "local_transport"
    try:
        # The capture process has a permanent loopback-only network guard.
        # The parent only uses allowlisted chain reads, after all miners exit.
        capture = directory / "loopback.json"
        command = [sys.executable,"-B","-m","luo_v2_bt","loopback","--draft",str(args.draft.resolve()),
                   "--expected",str(args.expected.resolve()),"--coordinator",args.coordinator,
                   "--ports",*map(str,args.ports),"--output",str(capture)]
        proc = subprocess.run(command,cwd=Path(__file__).resolve().parents[1],
                              capture_output=True, text=True, timeout=110)
        (directory/"capture.stderr").write_text(proc.stderr,encoding="utf-8")
        proc.check_returncode()
        live_key = json.loads(proc.stdout.splitlines()[-1], object_pairs_hook=unique_keys)["coordinator_public"]
        actual = read_json(capture)
        result = replay_report(actual, live_key)
        check_exchange(actual, draft, args.ports)
        if actual.get("fixture", {}).get("source_bundle_digest") != digest(draft):
            raise ValueError("Local receipt package did not bind the selected draft")
        if business_result(result, draft["baseline"]) != business_result(reference, draft["baseline"]):
            raise ValueError("OUSG findings, gaps, decisions or settlement differ from draft")
        if len(args.ports)==4:
            uids,values=ordinary_four(result["contribution_ledger"])
            summary={"mode":"offline-four","netuid":525,"coordinator_public":live_key,
                     "source_digest":digest(draft),"business_digest":digest(business_result(result,draft["baseline"])),
                     "ports":args.ports,"http_count":len(actual["responses"]),"scores":actual["scores"],
                     "unearned":actual["unearned"],"ordinary":{"uids":uids,"weights":values},
                     "live_roster_verified":False,"submitted_weights":None,"consensus":None,"incentive":None}
            save(directory/"summary.json",summary)
            return summary
        phase = "finalized_testnet_roster"
        snapshot = fetch_roster_525(metadata_cache=args.metadata_cache)
        save(directory/"metagraph-525.json",snapshot)
        phase = "weight_preview"
        preview = project(result["contribution_ledger"], snapshot, actual["bundle"]["roster"])
        save(directory/"weights-preview.json",preview)
        if not all(preview[name]["nonzero_count_ok"] and preview[name]["max_share_ok"]
                   for name in ("earned_only","owner_allocation_experiment_only")):
            raise ValueError("At least one hypothetical vector violates the observed count or cap")
        summary = {"status":"passed","mode":"dry-run","coordinator_public":live_key,
                   "draft_coordinator_public":args.coordinator,"source_draft_digest":digest(draft),
                   "source_file_sha256":hashlib.sha256(args.draft.read_bytes()).hexdigest(),
                   "expected_file_sha256":hashlib.sha256(args.expected.read_bytes()).hexdigest(),
                   "reference_business_digest":digest(business_result(reference, draft["baseline"])),
                   "observed_business_digest":digest(business_result(result, draft["baseline"])),
                   "local_round_id":actual["round_id"],"local_result_digest":digest(result),
                   "applications":[{"uid":x["uid"],"score":x["application_units"]} for x in preview["mapping"]],
                   "unearned":preview["unearned_units"],"http_count":len(actual["responses"]),
                   "local_ports":args.ports,"block":snapshot["height"],"block_hash":snapshot["finalized_hash"],
                   "files_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                                   for p in sorted(directory.iterdir()) if p.is_file()}}
        save(directory/"summary.json",summary)
        return summary
    except Exception as exc:
        save(directory/"failure.json",{"status":"incomplete","phase":phase,"error":str(exc)})
        raise
