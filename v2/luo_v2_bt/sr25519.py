"""Application signature verification for raw SR25519 signatures and SS58 public identities."""
import re

from bittensor_wallet import Keypair
from luo_v2_core.protocol import canonical, digest
from luo_v2_core.round import run_round
from offline import validate


def verify(address, payload, signature):
    if not isinstance(address, str) or not isinstance(signature, str) or not re.fullmatch("[0-9a-f]{128}", signature):
        return False
    try:
        return Keypair(ss58_address=address).verify(payload, bytes.fromhex(signature))
    except (ValueError, TypeError):
        return False


def replay_report(report, trusted_coordinator):
    if report["coordinator_public"] != trusted_coordinator:
        raise ValueError("Coordinator differs from trusted public identity")
    result = run_round(report["bundle"], trusted_coordinator, verify, validate)
    if digest(result) != report["replay_digest"] or canonical(result) != canonical(report["result"]):
        raise ValueError("Recorded result differs from authenticated replay")
    return result
