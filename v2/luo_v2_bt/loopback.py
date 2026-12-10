"""Loopback-only LUO test harness. Run with the existing btcli Python."""
import asyncio
import atexit
import json
import multiprocessing as mp
import os
import secrets
import socket
import sys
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


async def serve_miner(uid, control, coordinator):
    secret = Keypair.create_from_seed(secrets.token_hex(32))
    fixture = template()
    example = next(e["message"]["contribution"] for e in fixture["events"]
                   if e["received_uid"] == uid and e["message"]["phase"] == "reveal")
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
        stamp = clock.now()
        boundary = datetime.fromisoformat(m["commit_deadline"])
        end = datetime.fromisoformat(m["reveal_deadline"])
        frozen = digest(req["freeze"])
        if phase == "commit" and stamp <= boundary and not opened:
            c = dict(example, task_id=m["task_id"], round_id=m["round_id"])
            salt = new_salt()
            opened[frozen] = (c, salt)
            extra = {"commitment": commitment(m, secret.ss58_address, salt, c)}
        elif phase == "reveal" and boundary < stamp <= end and frozen in opened:
            c, salt = opened.pop(frozen)
            extra = {"contribution": c, "salt": salt}
        else:
            raise ValueError("Invalid phase or window")
        message = {k: m[k] for k in ("task_id", "round_id", "baseline_hash")}
        message.update(uid=uid, miner_hotkey=secret.ss58_address, phase=phase,
                       contribution_id=c["contribution_id"], manifest_hash=digest(m), **extra)
        synapse.reply = json.dumps({"message": message, "signature": sign(secret, message)})
        return synapse

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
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


def miner(uid, control, coordinator):
    sys.addaudithook(loopback_only)
    try:
        asyncio.run(serve_miner(uid, control, coordinator))
    finally:
        # SDK 10.5.0 registers this listener at interpreter exit, after the
        # spawned worker's queue cleanup. Drain it here while the pipe is open.
        listener = sdk_logging._listener
        atexit.unregister(listener.stop)
        listener.stop()


async def run():
    clock = RoundClock()
    coordinator = Keypair.create_from_seed(secrets.token_hex(32))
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
        for uid in (1, 2, 3):
            parent, child = ctx.Pipe()
            proc = ctx.Process(target=miner, args=(uid, child, owner), daemon=True)
            proc.start()
            child.close()
            workers.append((uid, proc, parent))
        for uid, proc, parent in workers:
            if not parent.poll(20):
                raise RuntimeError(f"Miner {uid} readiness timed out")
            pid, info = parent.recv()
            endpoints[uid] = AxonInfo.from_string(info)
            if pid != proc.pid or endpoints[uid].ip != "127.0.0.1":
                raise RuntimeError("Unexpected worker identity or address")
            pids[uid] = pid

        fixed = template()
        bundle = {k: fixed[k] for k in ("manifest","sources","baseline","rubric")}
        m = bundle["manifest"]
        start = clock.now()
        boundary = start + timedelta(seconds=3)
        end = boundary + timedelta(seconds=4)
        m.update(round_id="local-"+secrets.token_hex(8), cutoff_time=start.isoformat(),
                 commit_deadline=boundary.isoformat(), reveal_deadline=end.isoformat())
        bundle["roster"] = [{"uid":uid, "hotkey":e.hotkey} for uid,e in endpoints.items()]
        bundle["events"] = []
        freeze = freeze_receipt(bundle)
        bundle["freeze_signature"] = sign(coordinator, freeze)
        responses = []

        async def exchange(uid, phase):
            target = endpoints[uid]
            req = {"phase":phase, "manifest":m, "freeze":freeze,"attestation":bundle["freeze_signature"]}
            response = await client.call(target_axon=target, synapse=LuoRound(request=json.dumps(req)),
                                         timeout=2.5, deserialize=False)
            received = clock.now().isoformat()
            if response.dendrite.status_code != 200:
                raise RuntimeError(f"UID {uid} {phase}: {response.dendrite.status_code} {response.dendrite.status_message}")
            body = decode_json(response.reply)
            msg = body["message"]
            if (msg["uid"] != uid or msg["miner_hotkey"] != target.hotkey or msg["phase"] != phase
                    or not verify(target.hotkey, canonical(msg), body["signature"])):
                raise RuntimeError("Response signature, phase or UID mismatch")
            bundle["events"].append(dict(body, received_at=received, received_uid=uid))
            responses.append({"uid":uid, "pid":pids[uid], "port":target.port, "phase":phase,
                              "received_at":received, "http_status":200})

        for phase in ("commit","reveal"):
            if phase == "reveal":
                await asyncio.sleep(max(0, (boundary-clock.now()).total_seconds())+.02)
            await asyncio.gather(*(exchange(uid, phase) for uid in endpoints))
        await asyncio.sleep(max(0, (end-clock.now()).total_seconds())+.02)
        bundle["closed_at"] = clock.now().isoformat()
        bundle["close_signature"] = sign(coordinator, close_receipt(bundle))
        result = run_round(bundle, owner, verify, validate)
        replay = run_round(json.loads(json.dumps(bundle)), owner, verify, validate)
        ledger = result["contribution_ledger"]
        scores = {m["uid"]:m["contribution_units"] for m in ledger["miners"]}
        if scores != {1:40, 2:40, 3:15} or ledger["unearned_units"] != 5:
            raise RuntimeError(f"Settlement mismatch: {scores}")
        if canonical(result) != canonical(replay):
            raise RuntimeError("Replay mismatch")
        if sorted(a["reason"] for a in result["audit"]) != ["committed"]*3+["revealed"]*3:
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
                worker_exit_codes=exits, scores=scores, unearned=ledger["unearned_units"],
                replay_digest=digest(result), coordinator_public=owner, bundle=bundle, result=result)
