"""Live smoke test against Bedrock: every schema, real calls, non-zero exit on any failure.

python scripts/smoke_bedrock.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import BaseModel

from agents.schemas import DaySummary, DeviationJudgment, EveningCheckin, EvidenceAnswer, HealthProbe, MorningCheckin
from llm.bedrock import structured
from scoring.deviation import utterance_gate


async def main() -> int:
    failures = 0
    cases: list[tuple[str, str, str, type[BaseModel]]] = [
        ("probe", "You are a health check.", "Return ok=true and word='ready'.", HealthProbe),
        (
            "morning",
            "Write a warm morning greeting in Hindi (Devanagari), at most three sentences, only using the facts.",
            '{"name": "Amma", "reminders_today": ["BP tablet after breakfast"]}',
            MorningCheckin,
        ),
        (
            "judge",
            "Judge conservatively whether family should be involved.",
            str({"signals": utterance_gate("मुझे चक्कर आ रहा है").reasons, "her_words_today": "मुझे चक्कर आ रहा है"}),
            DeviationJudgment,
        ),
        (
            "evidence",
            "Answer only from records. No records were returned, so say you are not sure.",
            "Did Amma take her tablet?",
            EvidenceAnswer,
        ),
        (
            "evening",
            "Write a two-sentence evening check-in in Hindi (Devanagari), ending with one gentle question.",
            '{"name": "Amma", "medicines_still_pending": ["शुगर की गोली"]}',
            EveningCheckin,
        ),
        (
            "summary",
            "Summarise her day in one sentence and list lasting facts she stated.",
            "Her: आरव का पेपर सोमवार को है\nSuraksha: अच्छा।",
            DaySummary,
        ),
    ]
    for name, system, prompt, model in cases:
        try:
            out = await structured(f"smoke_{name}", system, prompt, model, max_turns=2)
            print(f"OK   {name}: {out.model_dump()}")
        except Exception as exc:
            failures += 1
            print(f"FAIL {name}: {exc} {getattr(exc, 'detail', '')}")
    return failures


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
