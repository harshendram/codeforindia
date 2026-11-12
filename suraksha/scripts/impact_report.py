"""Print programme-wide impact across every family exporting to the Aurora warehouse.

python scripts/impact_report.py            # last 30 days
python scripts/impact_report.py --days 90
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analytics import warehouse


def main(days: int) -> None:
    if not warehouse.enabled():
        raise SystemExit("ANALYTICS_CLUSTER_ARN / ANALYTICS_SECRET_ARN are not set (deploy with -c analytics=true).")
    report = asyncio.run(warehouse.program_report(days))
    print(json.dumps({"window_days": days, **report}, indent=2, default=str))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    main(parser.parse_args().days)
