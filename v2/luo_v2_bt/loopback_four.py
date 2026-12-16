"""Four-UID 525 coordinator. Reuses the archived miner without editing its pinned source."""
import asyncio
from copy import deepcopy
from datetime import timedelta
import json
import multiprocessing as mp
import os
import secrets
import sys
from unittest.mock import patch
from aiohttp import ClientSession

from .loopback import (AxonInfo, Dendrite, Keypair, LuoRound, RoundClock, StrictJSONResponse,
                       canonical, close_receipt, decode_json, digest, fixture_readings,
                       freeze_receipt, local_ports, loopback_only, miner, miner_inputs, run_round,
                       sign, validate, verify, verify_fixture_reveal)


async def run(*, draft, ports, coordinator_key=None, miner_key_loader=None, expected_keys=None):
    """Accept only a caller-authenticated four-miner fixture, using one key per worker."""
    sys.addaudithook(loopback_only)
    if (coordinator_key is None, miner_key_loader is None, expected_keys is None) not in (
            (True, True, True), (False, False, False)):
        raise ValueError("Live signer, worker loader and five expected public keys must be bound")
    if expected_keys is not None and (len(expected_keys)!=5 or len(set(expected_keys))!=5
                                      or coordinator_key.ss58_address!=expected_keys[0]):
        raise ValueError("Invalid coordinator or roster")
    ports = local_ports(ports,count=4)
    fixed = draft
    examples = miner_inputs(fixed, all_items=True,count=4)
    source_hash = digest(fixed)
    reviewer = Keypair.create_from_seed(secrets.token_hex(32)) if "semantic_reviewer" in fixed else None
    clock = RoundClock()
    coordinator = coordinator_key if coordinator_key is not None else Keypair.create_from_seed(secrets.token_hex(32))
    owner = coordinator.ss58_address
    ctx = mp.get_context("spawn")
    workers = []
    endpoints = {}
    pids = {}
    with patch("bittensor.core.dendrite.networking.get_external_ip", return_value="127.0.0.2"):
        client = Dendrite(wallet=coordinator)
    # SDK 10.5.0 decodes its outer HTTP document before returning the Synapse.
    client._session = ClientSession(response_class=StrictJSONResponse)
    try:
        # Serialize startup for interactive key loaders. The parent never receives
        # a miner signing key; each worker returns only its public AxonInfo.
        for uid in (1, 2, 3, 4):
            parent, child = ctx.Pipe()
            proc = ctx.Process(target=miner, daemon=True,
                               args=(uid, child, owner, examples[uid], ports[uid-1], miner_key_loader))
            proc.start()
            child.close()
            workers.append((uid, proc, parent))
            if not parent.poll(300 if miner_key_loader else 20):
                raise RuntimeError(f"Miner {uid} readiness timed out")
            try:
                pid, info = parent.recv()
            except EOFError as exc:
                raise RuntimeError(f"Miner {uid} failed before binding local port {ports[uid-1]}") from exc
            endpoints[uid] = AxonInfo.from_string(info)
            if pid != proc.pid or endpoints[uid].ip != "127.0.0.1":
                raise RuntimeError("Unexpected worker identity or address")
            if ports[uid-1] and endpoints[uid].port != ports[uid-1]:
                raise RuntimeError(f"Miner {uid} bound an unexpected port")
            if expected_keys is not None and endpoints[uid].hotkey != expected_keys[uid]:
                raise RuntimeError("Miner key differs from finalized binding")
            pids[uid] = pid

        bundle = {k: deepcopy(fixed[k]) for k in ("manifest","sources","baseline","rubric")}
        m = bundle["manifest"]
        start = clock.now()
        boundary = start + timedelta(seconds=3)
        end = boundary + timedelta(seconds=4)
        m.update(round_id=f"local-{source_hash}-{secrets.token_hex(8)}",
                 commit_deadline=boundary.isoformat(), reveal_deadline=end.isoformat())
        bundle["roster"] = [{"uid":uid, "hotkey":e.hotkey} for uid,e in endpoints.items()]
        bundle["events"] = []
        if reviewer is not None:
            bundle["semantic_reviewer"] = dict(fixed["semantic_reviewer"], public_key=reviewer.ss58_address)
            bundle["semantic_receipts"] = []
        freeze = freeze_receipt(bundle)
        bundle["freeze_signature"] = sign(coordinator, freeze)
        responses = []

        async def exchange(uid, phase, cid):
            target = endpoints[uid]
            req = {"phase":phase, "contribution_id":cid, "manifest":m, "freeze":freeze,"attestation":bundle["freeze_signature"]}
            response = await client.call(target_axon=target, synapse=LuoRound(request=json.dumps(req)),
                                         timeout=2.5, deserialize=False)
            received = clock.now().isoformat()
            if response.dendrite.status_code != 200:
                raise RuntimeError(f"UID {uid} {phase} failed")
            body = decode_json(response.reply)
            msg = body["message"]
            if (msg["uid"] != uid or msg["miner_hotkey"] != target.hotkey or msg["phase"] != phase
                    or msg["contribution_id"] != cid
                    or not verify(target.hotkey, canonical(msg), body["signature"])):
                raise RuntimeError("Response signature, phase or UID mismatch")
            if phase == "reveal":
                verify_fixture_reveal(bundle, uid, msg, examples[uid][cid])
            bundle["events"].append(dict(body, received_at=received, received_uid=uid))
            responses.append({"uid":uid, "pid":pids[uid], "port":target.port, "phase":phase,
                              "received_at":received, "http_status":200, "contribution_id":cid})

        async def exchange_miner(uid, phase):
            # The transport authenticates per-hotkey nonces in arrival order.
            for cid in examples[uid]:
                await exchange(uid, phase, cid)

        for phase in ("commit","reveal"):
            if phase == "reveal":
                await asyncio.sleep(max(0, (boundary-clock.now()).total_seconds())+.02)
            await asyncio.gather(*(exchange_miner(uid, phase) for uid in endpoints))
        await asyncio.sleep(max(0, (end-clock.now()).total_seconds())+.02)
        bundle["closed_at"] = clock.now().isoformat()
        provenance = []
        if reviewer is not None:
            bundle["semantic_receipts"], provenance = fixture_readings(fixed, bundle, examples, reviewer, sign)
        bundle["close_signature"] = sign(coordinator, close_receipt(bundle))
        result = run_round(bundle, owner, verify, validate)
        replay = run_round(json.loads(json.dumps(bundle)), owner, verify, validate)
        ledger = result["contribution_ledger"]
        scores = {m["uid"]:m["contribution_units"] for m in ledger["miners"]}
        if canonical(result) != canonical(replay):
            raise RuntimeError("Replay mismatch")
        count = sum(len(items) for items in examples.values())
        outcomes = sorted(a["reason"] for a in result["audit"] if a["phase"] in {"commit","reveal"})
        if outcomes != ["committed"]*count + ["revealed"]*count:
            raise RuntimeError("Round audit mismatch")
    finally:
        await client.aclose_session()
        for uid, proc, parent in workers:
            if proc.is_alive():
                try:
                    parent.send("stop")
                except (BrokenPipeError, EOFError):
                    pass
        for uid, proc, parent in workers:
            proc.join(timeout=4)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=3)
            parent.close()
    exits = {uid:proc.exitcode for uid,proc,_ in workers}
    if any(status != 0 for status in exits.values()):
        raise RuntimeError(f"Worker shutdown failed: {exits}")
    return dict(round_id=m["round_id"], validator_pid=os.getpid(), responses=responses,
                fixture={"source_bundle_digest":source_hash, "source_round_id":fixed["manifest"]["round_id"],
                         "source_reviewer":fixed.get("semantic_reviewer"),
                         "reading_mode":"reattested_fixture_decisions" if reviewer is not None else "none",
                         "receipt_links":provenance},
                worker_exit_codes=exits, scores=scores, unearned=ledger["unearned_units"],
                replay_digest=digest(result), coordinator_public=owner, bundle=bundle, result=result)
