"""
Record what actually happened to an unresolved deployment attempt.

    python -m control_plane.reconcile RECEIPTS_DIR PUBLICATION DESTINATION
        lists unresolved attempts. Add --decision and the other options to record one.

Check the destination first. Nothing is edited or deleted.
"""

import argparse
import json

from .receipts import DECISIONS, History, record_reconciliation


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="control_plane.reconcile", description=__doc__.strip())
    parser.add_argument("receipts_dir")
    parser.add_argument("publication_id")
    parser.add_argument("destination_id")
    parser.add_argument("--decision", choices=sorted(DECISIONS))
    parser.add_argument("--operator")
    parser.add_argument("--observation", help="what you saw on the destination")
    parser.add_argument("--intent-id")
    parser.add_argument("--receipt-file")
    parser.add_argument("--remote-id")
    parser.add_argument("--remote-status")
    parser.add_argument("--post-exists", action="store_true")
    args = parser.parse_args(argv)

    if not args.decision:
        unresolved = History(args.receipts_dir).unresolved(args.publication_id, args.destination_id)
        print(json.dumps(unresolved, indent=2))
        return 0
    if not (args.operator and args.observation):
        parser.error("--operator and --observation are required to record a decision")
    print(record_reconciliation(
        args.receipts_dir, args.publication_id, args.destination_id, args.decision,
        operator=args.operator, observation=args.observation, post_exists=args.post_exists,
        intent_id=args.intent_id, receipt_file=args.receipt_file,
        remote_id=args.remote_id, remote_status=args.remote_status,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
