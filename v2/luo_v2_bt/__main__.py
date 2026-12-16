"""Check SDK interfaces, capture a loopback round or preview NetUID 525 without broadcasting."""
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


def draft_options(parser, required):
    parser.add_argument("--draft", type=Path, required=required, help="signed Ed25519 source round")
    parser.add_argument("--expected", type=Path, required=required, help="source expected_result.json")
    parser.add_argument("--coordinator", required=required, help="pinned source coordinator verify key")
    parser.add_argument("--ports", nargs="+", type=int, metavar="PORT", required=required)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    preview = commands.add_parser("dry-run", help="three-miner 525 dry run or four-miner offline projection")
    draft_options(preview, True)
    preview.add_argument("--output-dir", required=True, type=Path, help="new directory for run evidence")
    preview.add_argument("--metadata-cache", type=Path, help="optional verified testnet metadata cache")
    local = commands.add_parser("loopback", help="run three or four local miners with ephemeral identities")
    local.add_argument("--output", required=True, type=Path, help="new local evidence file")
    draft_options(local, False)
    replay = commands.add_parser("replay", help="verify and replay a saved SR25519 round")
    replay.add_argument("file", type=Path)
    replay.add_argument("--coordinator", required=True, help="trusted coordinator public SS58 address")
    argv = sys.argv[1:]
    if argv[:1] == ["--dry-run"]:
        argv = ["dry-run", *argv[1:]]
    args = parser.parse_args(argv)
    os.umask(0o077)
    os.environ["READ_ONLY"] = "1"
    installed = check_sdk()
    if args.command == "dry-run":
        from .dry_run import dry_run
        print(json.dumps(dry_run(args), sort_keys=True, allow_nan=False))
        return
    if args.command == "replay":
        from offline import read_json
        from .sr25519 import replay_report
        result = replay_report(read_json(args.file), args.coordinator)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return
    if args.command == "loopback":
        from .isolation import loopback_only
        sys.addaudithook(loopback_only)
        if args.ports and len(args.ports)==4:
            if not args.draft:
                parser.error("Four miners require an authenticated source round")
            from .loopback_four import run
        else:
            from .loopback import run
        if args.output.exists():
            parser.error("Output file already exists")
        draft = None
        if any((args.draft,args.expected,args.coordinator)):
            if not all((args.draft,args.expected,args.coordinator)):
                parser.error("A draft needs --draft, --expected and --coordinator together")
            from .dry_run import load_reference
            draft, _ = load_reference(args.draft,args.expected,args.coordinator)
        report = asyncio.run(run(draft=draft, ports=args.ports))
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
