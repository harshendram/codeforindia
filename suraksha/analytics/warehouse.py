"""Program-wide impact in Amazon Aurora Serverless v2 (PostgreSQL), through the RDS Data API.

One Suraksha deployment cares for one family; an NGO or a state health programme running many of them
needs to see, across all of them, whether doses are being taken and how fast families answer. Each
night the worker writes yesterday's numbers for its family as one row in `daily_impact`:

- **De-identified.** The family is a keyed hash (`family_ref`), never a name, phone or id. No
  conversation, memory or medicine name ever leaves DynamoDB.
- **Idempotent.** The row is an upsert on (family_ref, day), so a retried night writes it once.
- **No driver, no VPC.** The Data API is plain HTTPS with IAM and a Secrets Manager secret, so the
  worker Lambda needs neither a PostgreSQL driver nor a network path into the cluster's VPC.

Disabled unless ANALYTICS_CLUSTER_ARN and ANALYTICS_SECRET_ARN are set (CDK context `analytics=true`).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from datetime import datetime
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

import impact
from config import ANALYTICS_CLUSTER_ARN, ANALYTICS_DATABASE, ANALYTICS_SECRET_ARN, AWS_REGION
from core import clock
from core.log import log
from core.secrets import secret
from store.repo import get_repo

#: After this local time the previous day is complete and can be exported.
EXPORT_AFTER = "00:30"
_BOTO = Config(retries={"mode": "standard", "max_attempts": 3}, connect_timeout=5, read_timeout=30)

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS daily_impact (
        family_ref        TEXT        NOT NULL,
        day               DATE        NOT NULL,
        region            TEXT        NOT NULL,
        checked_in        BOOLEAN     NOT NULL,
        reminders         INTEGER     NOT NULL,
        doses_taken       INTEGER     NOT NULL,
        doses_missed      INTEGER     NOT NULL,
        falls             INTEGER     NOT NULL,
        falls_resolved    INTEGER     NOT NULL,
        escalations       INTEGER     NOT NULL,
        answer_minutes    NUMERIC(8,1),
        messages_sent     INTEGER     NOT NULL,
        messages_failed   INTEGER     NOT NULL,
        exported_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (family_ref, day)
    )
    """,
    "CREATE INDEX IF NOT EXISTS daily_impact_day ON daily_impact (day)",
)

UPSERT = """
INSERT INTO daily_impact (family_ref, day, region, checked_in, reminders, doses_taken, doses_missed,
                          falls, falls_resolved, escalations, answer_minutes, messages_sent, messages_failed)
VALUES (:family_ref, :day, :region, :checked_in, :reminders, :doses_taken, :doses_missed,
        :falls, :falls_resolved, :escalations, :answer_minutes, :messages_sent, :messages_failed)
ON CONFLICT (family_ref, day) DO UPDATE SET
    checked_in = EXCLUDED.checked_in, reminders = EXCLUDED.reminders,
    doses_taken = EXCLUDED.doses_taken, doses_missed = EXCLUDED.doses_missed,
    falls = EXCLUDED.falls, falls_resolved = EXCLUDED.falls_resolved,
    escalations = EXCLUDED.escalations, answer_minutes = EXCLUDED.answer_minutes,
    messages_sent = EXCLUDED.messages_sent, messages_failed = EXCLUDED.messages_failed,
    exported_at = now()
"""

PROGRAM_REPORT = """
SELECT count(DISTINCT family_ref)                         AS families,
       count(*)                                          AS family_days,
       sum(CASE WHEN checked_in THEN 1 ELSE 0 END)       AS check_ins,
       sum(doses_taken)                                  AS doses_taken,
       sum(doses_missed)                                 AS doses_missed,
       sum(falls)                                        AS falls,
       sum(falls_resolved)                               AS falls_resolved,
       sum(escalations)                                  AS escalations,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY answer_minutes) AS median_answer_minutes,
       sum(messages_sent)                                AS messages_sent
FROM daily_impact
WHERE day >= current_date - CAST(:days AS INTEGER)
"""


class WarehouseError(Exception):
    """The Data API refused the statement or could not be reached."""


def enabled() -> bool:
    return bool(ANALYTICS_CLUSTER_ARN and ANALYTICS_SECRET_ARN)


@lru_cache(maxsize=1)
def _rds_data() -> Any:
    return boto3.client("rds-data", region_name=AWS_REGION, config=_BOTO)


def family_ref(parent_id: str) -> str:
    """A stable, keyed, one-way reference: the same family on every night, unrecoverable without the key."""
    key = (secret("ANALYTICS_SALT") or secret("HMAC_SECRET") or "suraksha").encode()
    return hmac.new(key, parent_id.encode(), hashlib.sha256).hexdigest()[:24]


def _param(name: str, value: Any) -> dict[str, Any]:
    if value is None:
        return {"name": name, "value": {"isNull": True}}
    if isinstance(value, bool):
        return {"name": name, "value": {"booleanValue": value}}
    if isinstance(value, int):
        return {"name": name, "value": {"longValue": value}}
    if isinstance(value, float):
        return {"name": name, "value": {"doubleValue": value}}
    return {"name": name, "value": {"stringValue": str(value)}}


def day_row(parent_id: str, day: str) -> dict[str, Any]:
    """One family's de-identified numbers for one local day."""
    counts = impact.compute_range(parent_id, day, day)
    return {
        "family_ref": family_ref(parent_id),
        "day": day,
        "region": AWS_REGION,
        "checked_in": counts["check_ins"] > 0,
        "reminders": int(counts["reminders_delivered"]),
        "doses_taken": int(counts.get("medicine_doses_taken") or 0),
        "doses_missed": int(counts.get("medicine_doses_missed") or 0),
        "falls": int(counts["falls_detected"]),
        "falls_resolved": int(counts["falls_resolved_by_her"]),
        "escalations": int(counts["escalations"]),
        "answer_minutes": counts["median_minutes_to_family_answer"],
        "messages_sent": sum(counts["messages_sent"].values()),
        "messages_failed": int(counts["messages_failed"]),
    }


async def execute(sql: str, values: dict[str, Any] | None = None) -> dict[str, Any]:
    params = [_param(k, v) for k, v in (values or {}).items()]
    for spec in params:
        if spec["name"] == "day":
            spec["typeHint"] = "DATE"
    request: dict[str, Any] = {
        "resourceArn": ANALYTICS_CLUSTER_ARN,
        "secretArn": ANALYTICS_SECRET_ARN,
        "database": ANALYTICS_DATABASE,
        "sql": sql,
        "parameters": params,
        "formatRecordsAs": "JSON",
    }
    try:
        return await asyncio.to_thread(lambda: _rds_data().execute_statement(**request))
    except (ClientError, BotoCoreError) as exc:
        raise WarehouseError(f"Aurora Data API: {exc}") from exc


_schema_ready = False


async def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    for statement in SCHEMA:
        await execute(statement)
    _schema_ready = True


async def export_day(parent_id: str, day: str) -> dict[str, Any]:
    await ensure_schema()
    row = day_row(parent_id, day)
    await execute(UPSERT, row)
    return row


async def maybe_export(parent_id: str, now: datetime) -> bool:
    """Once a night, after midnight: yesterday's row. Retried on the next sweep if Aurora is waking."""
    if not enabled() or now < clock.at_local(clock.local_date(now), EXPORT_AFTER):
        return False
    yesterday = clock.days_ago(1, now)
    repo = get_repo()
    if repo.get_day(parent_id, yesterday).get("analytics_exported"):
        return False
    try:
        await export_day(parent_id, yesterday)
    except WarehouseError as exc:
        # A paused Serverless v2 cluster can take a moment to resume; the next sweep tries again.
        log("analytics_export_failed", parent_id=parent_id, day=yesterday, error=str(exc))
        return False
    repo.update_day(parent_id, yesterday, analytics_exported=clock.iso(now))
    log("analytics_exported", parent_id=parent_id, day=yesterday)
    return True


async def program_report(days: int = 30) -> dict[str, Any]:
    """Every family in the programme, aggregated. Used by scripts/impact_report.py."""
    response = await execute(PROGRAM_REPORT, {"days": int(days)})
    rows = json.loads(response.get("formattedRecords") or "[]")
    return rows[0] if rows else {}
