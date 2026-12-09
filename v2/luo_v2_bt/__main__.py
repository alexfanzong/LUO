"""Check SDK interfaces or run the local SR25519 transport benchmark."""
import argparse
import asyncio
import json
import os
import platform
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def check_sdk():
    try:
        installed = version("bittensor")
    except PackageNotFoundError:
        raise SystemExit("Bittensor SDK 10.5.0 is required for the transport adapter") from None
    if installed != "10.5.0":
        raise SystemExit(f"Expected bittensor 10.5.0, found {installed}")
    return installed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    local = commands.add_parser("loopback", help="run three local miners with ephemeral identities")
    local.add_argument("--output", required=True, type=Path, help="new local evidence file")
    replay = commands.add_parser("replay", help="verify and replay a saved SR25519 round")
    replay.add_argument("file", type=Path)
    replay.add_argument("--coordinator", required=True, help="trusted coordinator public SS58 address")
    args = parser.parse_args()
    os.environ["READ_ONLY"] = "1"
    installed = check_sdk()
    if args.command == "replay":
        from offline import read_json
        from .sr25519 import replay_report
        result = replay_report(read_json(args.file), args.coordinator)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return
    if args.command == "loopback":
        from .isolation import loopback_only
        sys.addaudithook(loopback_only)
        from .loopback import run
        if args.output.exists():
            parser.error("Output file already exists")
        report = asyncio.run(run())
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
        print(json.dumps({k:v for k,v in report.items() if k not in ("result","bundle")}, sort_keys=True))
        return

    from bittensor.core.axon import Axon
    from bittensor.core.dendrite import Dendrite
    from bittensor.core.subtensor import Subtensor
    from bittensor.core.synapse import Synapse
    for api in (Synapse, Axon.attach, Dendrite.forward, Subtensor.set_weights):
        if not callable(api):
            raise SystemExit(f"Transport API unavailable: {api!r}")
    print(f"Offline API check passed: Python {platform.python_version()}, bittensor {installed}")


if __name__ == "__main__":
    main()
