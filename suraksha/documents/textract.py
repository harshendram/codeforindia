"""Reading a prescription with Amazon Textract.

A photo or a one-page scan (≤ 5 MB) is read synchronously with `AnalyzeDocument`. A PDF, or anything
larger, is staged in S3 and read with `StartDocumentAnalysis`, then collected later — the API answers
straight away and the one-minute sweep finishes the job.

`TABLES` and `FORMS` are requested on purpose: Indian prescriptions are very often a table (medicine
| dose | when | days), and plain OCR flattens that into prose the medicine finder reads badly.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from config import AWS_REGION

SYNC_MAX_BYTES = 5 * 1024 * 1024
FEATURES = ["TABLES", "FORMS"]
_BOTO = Config(retries={"mode": "adaptive", "max_attempts": 3}, connect_timeout=5, read_timeout=25)


class TextractError(Exception):
    """Textract or S3 refused the document or could not be reached."""


@dataclass
class DocumentText:
    """What a page says: its lines, its tables (rows of cells) and its labelled form fields."""

    lines: list[str] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)
    pages: int = 0

    def as_text(self) -> str:
        """One text for the medicine finder: lines, then each table row as "cell | cell | cell"."""
        parts = list(self.lines)
        for table in self.tables:
            parts.extend(" | ".join(cell for cell in row) for row in table if any(row))
        parts.extend(f"{key}: {value}" for key, value in self.fields.items())
        return "\n".join(parts)


@lru_cache(maxsize=1)
def _textract() -> Any:
    return boto3.client("textract", region_name=AWS_REGION, config=_BOTO)


@lru_cache(maxsize=1)
def _s3() -> Any:
    return boto3.client("s3", region_name=AWS_REGION, config=_BOTO)


def needs_async(data: bytes, mime_type: str) -> bool:
    """Synchronous analysis takes images and single-page files up to 5 MB; a PDF may have pages."""
    return len(data) > SYNC_MAX_BYTES or mime_type == "application/pdf"


# ---- parsing Textract's block graph -------------------------------------------------------


def _children(block: dict[str, Any], by_id: dict[str, dict[str, Any]], kind: str = "CHILD") -> list[dict[str, Any]]:
    ids = [i for rel in block.get("Relationships", []) if rel.get("Type") == kind for i in rel.get("Ids", [])]
    return [by_id[i] for i in ids if i in by_id]


def _text_of(block: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> str:
    words = []
    for child in _children(block, by_id):
        if child.get("BlockType") == "WORD":
            words.append(child.get("Text", ""))
        elif child.get("BlockType") == "SELECTION_ELEMENT" and child.get("SelectionStatus") == "SELECTED":
            words.append("[x]")
    return " ".join(w for w in words if w).strip()


def parse_blocks(blocks: list[dict[str, Any]]) -> DocumentText:
    by_id = {b["Id"]: b for b in blocks if "Id" in b}
    doc = DocumentText()
    doc.pages = sum(1 for b in blocks if b.get("BlockType") == "PAGE")
    doc.lines = [b["Text"] for b in blocks if b.get("BlockType") == "LINE" and b.get("Text")]

    for table in (b for b in blocks if b.get("BlockType") == "TABLE"):
        cells = {
            (int(cell.get("RowIndex", 0)), int(cell.get("ColumnIndex", 0))): _text_of(cell, by_id)
            for cell in _children(table, by_id)
            if cell.get("BlockType") == "CELL"
        }
        if not cells:
            continue
        rows = max(r for r, _ in cells)
        cols = max(c for _, c in cells)
        doc.tables.append([[cells.get((r, c), "") for c in range(1, cols + 1)] for r in range(1, rows + 1)])

    for key in (b for b in blocks if b.get("BlockType") == "KEY_VALUE_SET" and "KEY" in b.get("EntityTypes", [])):
        label = _text_of(key, by_id).rstrip(":").strip()
        values = _children(key, by_id, "VALUE")
        value = " ".join(_text_of(v, by_id) for v in values).strip()
        if label and value:
            doc.fields[label] = value
    return doc


# ---- calling Textract ---------------------------------------------------------------------


async def analyze_bytes(data: bytes) -> DocumentText:
    """Synchronous analysis of a photo or a single-page document."""
    try:
        response = await asyncio.to_thread(lambda: _textract().analyze_document(Document={"Bytes": data}, FeatureTypes=FEATURES))
    except (ClientError, BotoCoreError) as exc:
        raise TextractError(f"Textract could not read the document: {exc}") from exc
    return parse_blocks(response.get("Blocks", []))


async def stage(bucket: str, key: str, data: bytes, mime_type: str) -> None:
    try:
        await asyncio.to_thread(
            lambda: _s3().put_object(Bucket=bucket, Key=key, Body=data, ContentType=mime_type, ServerSideEncryption="AES256")
        )
    except (ClientError, BotoCoreError) as exc:
        raise TextractError(f"Could not stage the document: {exc}") from exc


async def start_async(bucket: str, key: str) -> str:
    """Start a multi-page analysis. Returns the Textract job id."""
    try:
        response = await asyncio.to_thread(
            lambda: _textract().start_document_analysis(
                DocumentLocation={"S3Object": {"Bucket": bucket, "Name": key}}, FeatureTypes=FEATURES
            )
        )
    except (ClientError, BotoCoreError) as exc:
        raise TextractError(f"Textract could not start: {exc}") from exc
    return str(response["JobId"])


async def fetch_async(job_id: str) -> DocumentText | None:
    """The finished analysis, or None while Textract is still reading. Raises if it failed."""
    blocks: list[dict[str, Any]] = []
    token: str | None = None
    while True:
        kwargs: dict[str, Any] = {"JobId": job_id, "MaxResults": 1000}
        if token:
            kwargs["NextToken"] = token
        try:
            response = await asyncio.to_thread(_textract().get_document_analysis, **kwargs)
        except (ClientError, BotoCoreError) as exc:
            raise TextractError(f"Textract job {job_id}: {exc}") from exc
        status = response.get("JobStatus")
        if status == "IN_PROGRESS":
            return None
        if status == "FAILED":
            raise TextractError(f"Textract job {job_id} failed: {response.get('StatusMessage', '')}")
        blocks.extend(response.get("Blocks", []))
        token = response.get("NextToken")
        if not token:
            return parse_blocks(blocks)
