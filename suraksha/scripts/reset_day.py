"""Clear today's live items so a rehearsal starts from a clean morning.

Keeps the profile, roster, reminders, consent rules, memories, simulated history, the outreach log
and the audit log. Removes alerts, investigations, escalations, messages, signals, conversation
turns, medicine follow-ups, today's medicine adherence and dedupe guards.

    python scripts/reset_day.py            # dry run
    python scripts/reset_day.py --yes
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from boto3.dynamodb.conditions import Key

from config import PARENT_ID
from core import clock
from store.repo import _pk, get_repo

CLEAR_PREFIXES = (
    "ALERT#",
    "INVESTIGATION#",
    "ESC#",
    "ESC_ACTIVE",
    "MSG#",
    "SIGNAL#",
    "TURN#",
    "DEDUPE#",
    "FOLLOWUP#",
)


def _all_keys(parent_id: str) -> list[str]:
    repo = get_repo()
    kwargs: dict[str, Any] = {"KeyConditionExpression": Key("pk").eq(_pk(parent_id)), "ProjectionExpression": "sk"}
    keys: list[str] = []
    while True:
        resp = repo.table.query(**kwargs)
        keys.extend(item["sk"] for item in resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            return keys
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def main(parent_id: str, apply: bool) -> None:
    repo = get_repo()
    today = clock.local_date()
    doomed = [sk for sk in _all_keys(parent_id) if sk.startswith(CLEAR_PREFIXES) or sk.startswith(f"ADHERENCE#{today}#")]
    day = repo.get_day(parent_id, today)
    print(f"{len(doomed)} operational items; today = { {k: day.get(k) for k in ('wake_at', 'checkin_at', 'im_okay_at')} }")
    if not apply:
        print("dry run — pass --yes to clear")
        return
    with repo.table.batch_writer() as batch:
        for sk in doomed:
            batch.delete_item(Key={"pk": _pk(parent_id), "sk": sk})
    repo.table.delete_item(Key={"pk": _pk(parent_id), "sk": f"DAY#{today}"})
    print("cleared; profile, family, reminders, consent rules, memories, logs and simulated history kept")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent", default=PARENT_ID)
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    main(args.parent, args.yes)
