"""The fall script. Fixed words, no model.

Everything Suraksha says between the impact and the ringing phone is written here, in full, in the
order she hears it. A fall is the one moment that cannot afford a model: an LLM call adds seconds
she is lying on the floor for, can fail over to a second provider mid-sentence, and says it
differently every time. Her answer is read with a keyword check, for the same reason.

Only the transcription of her voice is still a service call, because there is no way around it.

  1. ASK      — "क्या आप उठ सकती हैं?"
  2. reads_as_okay(her answer)
     yes → REASSURE, and nothing more happens
     no  → CALLING, naming whoever is nearest; the escalation rings their phone (Twilio) and
           messages them on WhatsApp
  3. nothing is asked of her after that.
"""

from __future__ import annotations

import re
from typing import Any

from core import nearby
from core.names import display

#: She said she can get up, or that she is fine. Checked second, so a negation wins.
_OKAY = re.compile(
    r"हाँ|हां|ठीक|ठिक|उठ (सकती|सकता|गई|गयी|रही)|खड़ी हो|मैं ठीक|कोई बात नहीं"
    r"|\b(haan|han|theek|thik|sahi|uth\s*(sakti|gayi|gai)|ok|okay|fine|yes|yeah|alright|all right)\b"
    r"|\bi (can|could) get up\b|\bi'?m (ok|okay|fine|alright)\b",
    re.IGNORECASE,
)

#: She cannot get up, or she is hurt. Checked first: "उठ नहीं पा रही" contains "उठ".
_NOT_OKAY = re.compile(
    r"नहीं|नही|ना\b|उठ नहीं|नहीं उठ|गिर (गई|गयी)|दर्द|चोट|मदद|बचाओ|हिल नहीं|पैर|कमर"
    r"|\b(nahi|nahin|na|nai)\b|\b(can'?t|cannot|can not|unable|help|hurt|pain|stuck|fell)\b"
    r"|\bi (can'?t|cannot) get up\b",
    re.IGNORECASE,
)


def ask(profile: dict[str, Any]) -> tuple[str, str]:
    """What the watch says the moment it believes she has fallen."""
    if profile.get("language") == "hi-IN":
        return f"{display(profile, 'hi-IN')}, लगता है आप गिर गई हैं। क्या आप उठ सकती हैं?", "hi-IN"
    return f"{profile.get('name', 'Amma')}, it looked like you may have fallen. Can you get up?", "en-IN"


def reads_as_okay(text: str) -> bool:
    """Whether her answer means she can get up.

    Silence is not reassurance, and neither is a sentence this cannot read: after a fall, anything
    that is not clearly "I'm fine" is treated as needing someone there.
    """
    words = (text or "").strip()
    if not words:
        return False
    if _NOT_OKAY.search(words):
        return False
    return bool(_OKAY.search(words))


def reassure(profile: dict[str, Any]) -> tuple[str, str]:
    """She got up. Nobody is called, and she is not questioned further."""
    if profile.get("language") == "hi-IN":
        return f"ठीक है {display(profile, 'hi-IN')}। मैं यहीं हूँ, ज़रूरत हो तो बताइएगा।", "hi-IN"
    return "Good. I'm right here if you need me.", "en-IN"


def calling(profile: dict[str, Any], member: dict[str, Any], *, by_phone: bool = True) -> tuple[str, str]:
    """Her location checked, who is nearest, how far, and how they are being reached right now.

    `by_phone` is whether the escalation will actually ring their phone; when it cannot (no number
    on file, no voice line configured) she is told a message has gone instead — never a call that
    is not happening.
    """
    language = profile.get("language", "hi-IN")
    far = nearby.how_far(member["distance_km"], language)
    if language == "hi-IN":
        name = member.get("name_hi") or member["name"]
        relation = "बेटे" if member.get("relation") == "son" else "बेटी"
        action = "मैं उन्हें अभी फ़ोन कर रही हूँ।" if by_phone else "मैंने उन्हें अभी संदेश भेजा है।"
        return (
            f"{display(profile, 'hi-IN')}, मैंने आपकी जगह देख ली है। आपके {relation} {name} सबसे पास हैं, सिर्फ़ {far} दूर। {action}",
            "hi-IN",
        )
    relation = member.get("relation", "child")
    pronoun = "him" if relation == "son" else "her"
    action = f"I am calling {pronoun} now." if by_phone else f"I have messaged {pronoun} just now."
    return (
        f"{profile.get('name', 'Amma')}, I have checked where you are. "
        f"Your {relation} {member['name']} is closest, just {far} away. {action}",
        "en-IN",
    )


def calling_nobody(profile: dict[str, Any]) -> tuple[str, str]:
    """No family member is reporting a location. Someone is still coming — say so plainly."""
    if profile.get("language") == "hi-IN":
        return f"{display(profile, 'hi-IN')}, मैं अभी मदद बुला रही हूँ। कोई आ रहा है।", "hi-IN"
    return "I'm getting help to you now. Someone is coming.", "en-IN"
