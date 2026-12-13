"""Loopback-only LUO test harness. Run with the existing btcli Python."""
import asyncio
import atexit
import json
import multiprocessing as mp
import os
import secrets
import socket
import sys
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import patch

V2 = Path(__file__).resolve().parents[1]

from aiohttp import ClientSession
from bittensor.core.axon import Axon
from bittensor.core.chain_data.axon_info import AxonInfo
from bittensor.core.dendrite import Dendrite
from bittensor.core.synapse import Synapse
from bittensor.utils.btlogging import logging as sdk_logging
from bittensor_wallet import Keypair
from uvicorn import Server
from .isolation import loopback_only
from .rehearsal import fixture_readings, local_ports, miner_inputs, verify_fixture_reveal
from .sr25519 import verify
from .receiver import RoundClock, StrictJSONResponse, decode_json
from offline import validate
from luo_v2_core.protocol import canonical, commitment, digest, new_salt
from luo_v2_core.round import close_receipt, freeze_receipt, run_round


class LuoRound(Synapse):
    request: str = ""
    reply: str = ""
    required_hash_fields: ClassVar[tuple[str, ...]] = ("request",)


def sign(key, message):
    return key.sign(canonical(message)).hex()


def template():
    return json.loads((V2 / "examples/offline/signed-round.json").read_text())


async def serve_miner(uid, control, coordinator, examples, local_port, key_loader):
    secret = key_loader(uid) if key_loader else Keypair.create_from_seed(secrets.token_hex(32))
    opened = {}
    clock = RoundClock()

    async def forward(synapse: LuoRound) -> LuoRound:
        req = decode_json(synapse.request)
        m = req["manifest"]
        if synapse.dendrite.hotkey != coordinator or req["freeze"]["manifest_hash"] != digest(m):
            raise ValueError("Wrong session")
        if not verify(coordinator, canonical(req["freeze"]), req["attestation"]):
            raise ValueError("Invalid freeze")
        phase = req["phase"]
        cid = req["contribution_id"]
        stamp = clock.now()
        boundary = datetime.fromisoformat(m["commit_deadline"])
        end = datetime.fromisoformat(m["reveal_deadline"])
        frozen = digest(req["freeze"])
        key = (frozen, cid)
        if phase == "commit" and stamp <= boundary and key not in opened:
            c = dict(examples[cid], round_id=m["round_id"])
            salt = new_salt()
            opened[key] = (c, salt)
            extra = {"commitment": commitment(m, secret.ss58_address, salt, c)}
        elif phase == "reveal" and boundary < stamp <= end and key in opened:
            c, salt = opened.pop(key)
            extra = {"contribution": c, "salt": salt}
        else:
            raise ValueError("Invalid phase or window")
        message = {k: m[k] for k in ("task_id", "round_id", "baseline_hash")}
        message.update(uid=uid, miner_hotkey=secret.ss58_address, phase=phase,
                       contribution_id=c["contribution_id"], manifest_hash=digest(m), **extra)
        synapse.reply = json.dumps({"message": message, "signature": sign(secret, message)})
        return synapse

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", local_port))
        addr, port = sock.getsockname()
        ax = Axon(wallet=SimpleNamespace(hotkey=secret, coldkeypub=secret), port=port,
                  ip=addr, external_ip=addr, max_workers=1)
        ax.attach(forward_fn=forward)
        ax.fast_config.host = addr
        server = Server(ax.fast_config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Server exited before ready")
                await asyncio.sleep(.02)
            control.send((os.getpid(), ax.info().to_string()))
            while not control.poll():
                if task.done():
                    raise RuntimeError("Server stopped unexpectedly")
                await asyncio.sleep(.03)
        finally:
            server.should_exit = True
            await task
            control.close()


def miner(uid, control, coordinator, examples, local_port, key_loader):
    sys.addaudithook(loopback_only)
    try:
        asyncio.run(serve_miner(uid, control, coordinator, examples, local_port, key_loader))
    finally:
        # SDK 10.5.0 registers this listener at interpreter exit, after the
        # spawned worker's queue cleanup. Drain it here while the pipe is open.
        listener = sdk_logging._listener
        atexit.unregister(listener.stop)
        listener.stop()


async def run(*, draft=None, ports=None, coordinator_key=None, miner_key_loader=None):
    """Run a legacy or custom fixture. The caller pins the draft coordinator and verifies its replay."""
    if (coordinator_key is None) != (miner_key_loader is None):
        raise ValueError("A coordinator and a miner loader must be supplied together")
    ports = local_ports(ports)
    fixed = template() if draft is None else draft
    examples = miner_inputs(fixed, all_items=draft is not None)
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
        for uid in (1, 2, 3):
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
            pids[uid] = pid

        bundle = {k: deepcopy(fixed[k]) for k in ("manifest","sources","baseline","rubric")}
        m = bundle["manifest"]
        start = clock.now()
        boundary = start + timedelta(seconds=3)
        end = boundary + timedelta(seconds=4)
        if draft is None:
            m["cutoff_time"] = start.isoformat()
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
                raise RuntimeError(f"UID {uid} {phase}: {response.dendrite.status_code} {response.dendrite.status_message}")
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
        if draft is None and (scores != {1:40, 2:40, 3:15} or ledger["unearned_units"] != 5):
            raise RuntimeError(f"Settlement mismatch: {scores}")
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
