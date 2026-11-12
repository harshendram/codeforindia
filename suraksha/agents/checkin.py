"""The wrist check-in. Fixed words, no model.

Two questions and a close. She taps Check in, Suraksha asks about her tablet, then about whether
she has eaten, then lets her go — the same three beats every time, in the same words, read from
here rather than generated. Her answers are read with a keyword check.

  turn 0  ASK_TABLET   "बीपी की गोली ले ली आपने?"
  turn 1  her answer → ASK_FOOD, warmer or gentler depending on what she said
  turn 2  her answer → CLOSE, and the watch stops listening

The greeting follows the clock, and the tablet is named from her own reminder rather than called
"दवा", because being asked about your BP tablet by name is what makes it sound like someone who
knows you.

Nothing here has a side effect: no reminder is created, nobody is messaged. This is the spoken
script only. The tablet at home still talks to the full companion agent, which is where setting a
reminder or a privacy rule by voice actually happens.
"""

from __future__ import annotations

import re
from typing import Any

from core.names import display

#: "हाँ" — she did.
_YES = re.compile(
    r"हाँ|हां|जी|ले ली|ले लिया|कर ली|कर लिया|खा ली|खा लिया|पी ली|ठीक|हो गया|हो गई"
    r"|\b(haan|han|ji|yes|yeah|yep|ok|okay|done|taken|ate|had)\b",
    re.IGNORECASE,
)

#: "नहीं" — she did not. Checked first: "ले नहीं पाई" contains "ले".
_NO = re.compile(
    r"नहीं|नही|ना\b|नई|भूल|अभी नहीं|बाद में"
    r"|\b(nahi|nahin|nai|na|no|not|forgot|later|skip)\b",
    re.IGNORECASE,
)

#: She is not well. This ends the check-in early and gently.
_UNWELL = re.compile(
    r"तबीयत|दर्द|चक्कर|कमज़ोर|कमजोर|बुखार|उल्टी|साँस|सांस|अच्छा नहीं|ठीक नहीं|थकान|थकी"
    r"|\b(pain|dizzy|weak|fever|tired|unwell|not well|breathless|giddy)\b",
    re.IGNORECASE,
)


def _greeting(hour: int) -> str:
    if hour < 12:
        return "सुप्रभात"
    if hour < 17:
        return "नमस्ते"
    return "शुभ संध्या"


def said_no(text: str) -> bool:
    return bool(_NO.search(text or ""))


def said_yes(text: str) -> bool:
    words = (text or "").strip()
    return bool(words) and not said_no(words) and bool(_YES.search(words))


def sounds_unwell(text: str) -> bool:
    return bool(_UNWELL.search(text or ""))


def opening(profile: dict[str, Any], *, hour: int, tablet: str) -> str:
    """Beat one, the moment she taps Check in."""
    return f"{_greeting(hour)} {display(profile, 'hi-IN')}। {tablet} ले ली आपने?"


def after_tablet(text: str) -> str:
    """Beat two: whatever she said about the tablet, acknowledged, then the second question."""
    if sounds_unwell(text):
        return "अच्छा। कुछ खाया आपने?"
    if said_no(text):
        return "कोई बात नहीं, अभी ले लीजिए। कुछ खाया आपने?"
    if said_yes(text):
        return "अच्छा है। कुछ खाया आपने?"
    return "ठीक है। कुछ खाया आपने?"


def close(profile: dict[str, Any], text: str) -> str:
    """Beat three. Nothing is asked here, so the watch stops listening after it."""
    name = display(profile, "hi-IN")
    if sounds_unwell(text):
        return f"आप आराम कीजिए, {name}। मैं यहीं हूँ।"
    if said_no(text):
        return f"थोड़ा कुछ खा लीजिएगा ज़रूर, {name}। मैं यहीं हूँ, कुछ भी चाहिए तो बता दीजिएगा।"
    return f"सुनकर अच्छा लगा, {name}। मैं यहीं हूँ, कुछ भी चाहिए तो बता दीजिएगा।"


def parting(profile: dict[str, Any]) -> str:
    """If she keeps talking past the close, she is let go warmly rather than answered again."""
    return f"मैं यहीं हूँ, {display(profile, 'hi-IN')}। आराम कीजिए।"
