"""Read-only market release diagnosis, with an explicit recovery command."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .config import DATA_ROOT, DATABASE_PATH
from .storage import inspect_release, recover_prepared_release
from .update_data import _exclusive_update


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect the ETF/index release pointer and SQLite state")
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    parser.add_argument("--recover", action="store_true", help="Run existing gated recovery under the update lock")
    args = parser.parse_args(argv)
    if args.recover:
        with _exclusive_update(args.data_root):
            recovery = recover_prepared_release(args.data_root, args.database)
            report = inspect_release(args.data_root, args.database)
            report["recovery"] = recovery
    else:
        report = inspect_release(args.data_root, args.database)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["state"] == "CONSISTENT" else 2


if __name__ == "__main__":
    raise SystemExit(main())
