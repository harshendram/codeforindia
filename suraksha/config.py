"""Suraksha runtime config. Every value is an env var so local, Lambda and tests share one code path."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

SURAKSHA_ROOT = Path(__file__).resolve().parent
load_dotenv(SURAKSHA_ROOT / ".env")
load_dotenv(SURAKSHA_ROOT.parent / ".env")


def _s(key: str, default: str = "") -> str:
    return (os.getenv(key) or default).strip()


def _i(key: str, default: int) -> int:
    raw = _s(key)
    return int(raw) if raw else default


def _b(key: str) -> bool:
    return _s(key).lower() in ("1", "true", "yes", "on")


PARENT_ID = _s("SURAKSHA_PARENT_ID", "amma")
HOST = _s("SURAKSHA_HOST", "0.0.0.0")
PORT = _i("SURAKSHA_PORT", 8002)
TZ = _s("SURAKSHA_TZ", "Asia/Kolkata")

AWS_REGION = _s("AWS_REGION", _s("AWS_DEFAULT_REGION", "us-east-1"))
# Nova 2 Lite has no in-region id: use a us./eu./jp. geo profile or global.
BEDROCK_MODEL_ID = _s("BEDROCK_MODEL_ID", "us.amazon.nova-2-lite-v1:0")
BEDROCK_MAX_TOKENS = _i("BEDROCK_MAX_TOKENS", 800)
# Bedrock (Nova) leads; OpenAI answers when it cannot. bedrock | openai
# Set SURAKSHA_LLM_PROVIDER=openai to put OpenAI first while Bedrock access is blocked.
LLM_PROVIDER = _s("SURAKSHA_LLM_PROVIDER", "bedrock")
OPENAI_MODEL_ID = _s("SURAKSHA_OPENAI_MODEL", "gpt-4o-mini")
# Backup, used only when the primary fails. "none" disables it.
FALLBACK_PROVIDER = _s("SURAKSHA_FALLBACK_PROVIDER", "openai")
# Optional override of the backup model's id; empty uses that provider's default.
FALLBACK_MODEL_ID = _s("SURAKSHA_FALLBACK_MODEL_ID")
# Second region for the same Bedrock model. A turn that fails on a throttle or a 5xx in the
# primary region is retried there before the backup provider is tried. Empty disables it.
BEDROCK_FAILOVER_REGION = _s("BEDROCK_FAILOVER_REGION")

TABLE_NAME = _s("SURAKSHA_TABLE", "Suraksha")
STATE_MACHINE_ARN = _s("SURAKSHA_STATE_MACHINE_ARN")
SECRET_NAME = _s("SURAKSHA_SECRET_NAME")  # AWS Secrets Manager bundle; empty locally (env vars win)

COGNITO_USER_POOL_ID = _s("COGNITO_USER_POOL_ID")
COGNITO_CLIENT_ID = _s("COGNITO_CLIENT_ID")

# Sarvam Bulbul is the voice; Polly is the fallback when Sarvam cannot answer. "polly" pins Polly.
TTS_PROVIDER = _s("SURAKSHA_TTS_PROVIDER", "sarvam")
SARVAM_TTS_MODEL = _s("SARVAM_TTS_MODEL", "bulbul:v3")
SARVAM_TTS_SPEAKER = _s("SARVAM_TTS_SPEAKER", "priya")
SARVAM_TTS_SAMPLE_RATE = _i("SARVAM_TTS_SAMPLE_RATE", 24000)
# mp3, not wav: measured against the live API, wav costs 10s and 186KB where mp3 costs 2.4s
# and 79KB for the same sentence. On a watch over a hotspot that is the difference between
# Suraksha speaking after a fall and the request timing out.
SARVAM_TTS_CODEC = _s("SARVAM_TTS_CODEC", "mp3")
POLLY_VOICE = _s("SURAKSHA_POLLY_VOICE", "Kajal")
POLLY_ENGINE = _s("SURAKSHA_POLLY_ENGINE", "generative")
# Speech-to-text provider: "sarvam" (Saaras, best for Hinglish/Indic code-mix) or "transcribe".
STT_PROVIDER = _s("SURAKSHA_STT_PROVIDER", "sarvam")
SARVAM_STT_MODEL = _s("SARVAM_STT_MODEL", "saaras:v3")
# codemix keeps her Hindi-English sentences mixed instead of flattening them into one language.
SARVAM_STT_MODE = _s("SARVAM_STT_MODE", "codemix")  # transcribe | codemix | translit | verbatim
# "identify" lets Transcribe pick en-IN/hi-IN per clip; "fixed" uses the parent's language.
TRANSCRIBE_MODE = _s("SURAKSHA_TRANSCRIBE_MODE", "identify")

VAPID_SUBJECT = _s("SURAKSHA_VAPID_SUBJECT", "mailto:suraksha@example.org")
PUBLIC_WEB_URL = _s("PUBLIC_WEB_URL", "http://localhost:3000")
# Public origin of this API as Twilio sees it. Webhook signatures are computed over this URL, and
# call / status callbacks are built from it. Empty disables callbacks (sends still work).
PUBLIC_API_URL = _s("PUBLIC_API_URL").rstrip("/")
CORS_ORIGINS = [o.strip() for o in _s("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()]

# Dev-only conveniences (reset endpoint, header-based identity). Never set on the deployed stack.
DEV_TOOLS = _b("SURAKSHA_DEV_TOOLS")

ESCALATION_CONTACT_TIMEOUT = _i("ESCALATION_CONTACT_TIMEOUT", 180)
INVESTIGATION_WINDOW_MIN = _i("INVESTIGATION_WINDOW_MIN", 15)
# A possible fall is asked about first, but waits far less before involving family.
FALL_WINDOW_MIN = _i("FALL_WINDOW_MIN", 2)
WAKE_GRACE_MIN = _i("WAKE_GRACE_MIN", 15)
FAMILY_ASK_DAILY_LIMIT = _i("FAMILY_ASK_DAILY_LIMIT", 20)
MESSAGE_EXPIRY_MIN = _i("MESSAGE_EXPIRY_MIN", 120)

# Outreach beyond the app (WhatsApp, SMS, phone calls) through Twilio.
#   auto    — live when Twilio credentials are present, dry run otherwise (default)
#   live    — always send; a missing credential is reported as a failed send
#   dry_run — build every request exactly as it would be sent, record it, but do not send it
OUTREACH_MODE = _s("SURAKSHA_OUTREACH_MODE", "auto").lower()
# Twilio's Amazon Polly voices; Kajal speaks both Indian English and Hindi.
TWILIO_VOICE = _s("TWILIO_VOICE", "Polly.Kajal-Neural")
# Which service carries each route. WhatsApp is always Twilio.
#   SMS:   twilio | sns      (Amazon SNS; Indian numbers need a DLT entity and template id)
#   Voice: twilio | connect  (Amazon Connect outbound contact through a contact flow)
SMS_PROVIDER = _s("SURAKSHA_SMS_PROVIDER", "twilio").lower()
VOICE_PROVIDER = _s("SURAKSHA_VOICE_PROVIDER", "twilio").lower()
SNS_SENDER_ID = _s("SNS_SENDER_ID")
# India's DLT registration (TRAI) for transactional SMS through Amazon SNS.
SNS_ENTITY_ID = _s("SNS_ENTITY_ID")
SNS_TEMPLATE_ID = _s("SNS_TEMPLATE_ID")
CONNECT_INSTANCE_ID = _s("CONNECT_INSTANCE_ID")
CONNECT_CONTACT_FLOW_ID = _s("CONNECT_CONTACT_FLOW_ID")
CONNECT_SOURCE_PHONE = _s("CONNECT_SOURCE_PHONE")
# Operational alerts (escalations that failed, sends that could not go out) are mirrored here.
OPS_TOPIC_ARN = _s("OPS_TOPIC_ARN")

# Prescriptions: Amazon Textract reads the page, Amazon Comprehend Medical finds the medicines.
# Documents too large (or too many pages) for a synchronous read are staged in this S3 bucket.
DOCUMENTS_BUCKET = _s("DOCUMENTS_BUCKET")
MEDICINE_MIN_CONFIDENCE = float(_s("MEDICINE_MIN_CONFIDENCE", "0.75"))

# Program-wide impact (Aurora Serverless v2 through the RDS Data API). Empty disables the export.
ANALYTICS_CLUSTER_ARN = _s("ANALYTICS_CLUSTER_ARN")
ANALYTICS_SECRET_ARN = _s("ANALYTICS_SECRET_ARN")
ANALYTICS_DATABASE = _s("ANALYTICS_DATABASE", "suraksha_impact")

# Medicines: ask again if a dose is not confirmed, then record it as missed.
MED_FOLLOWUP_MIN = _i("MED_FOLLOWUP_MIN", 20)
MED_MISSED_MIN = _i("MED_MISSED_MIN", 60)
# A family member's shared location older than this is not used to decide who is nearest.
LOCATION_STALE_MIN = _i("LOCATION_STALE_MIN", 120)
# Evening wind-down check-in (local time) and the nightly conversation summary.
EVENING_CHECKIN_AT = _s("EVENING_CHECKIN_AT", "20:30")
DAY_SUMMARY_AT = _s("DAY_SUMMARY_AT", "22:30")
# How many long-term memories are placed in front of the companion on each turn.
MEMORY_CONTEXT_LIMIT = _i("MEMORY_CONTEXT_LIMIT", 12)


def on_lambda() -> bool:
    return bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
