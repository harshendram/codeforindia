# Suraksha API and agents

FastAPI service that runs on AWS Lambda (Lambda Web Adapter) and locally under uvicorn. See the
[project README](../README.md) for what Suraksha does and [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md)
for how it fits together.

## Layout

```
app.py              HTTP API (routes below)
auth.py             Cognito JWT / device key / dev identity
config.py           every setting, from environment variables
agents/             companion (tools), orchestrator (event engine), family_qa, handoff,
                    guard_call, fall and check-in scripts, typed model outputs (schemas.py)
policy/             Cedar base policies, parent rules from templates, ConsentGuard hook, tiers
proactive/          message channel (tablet + watch copies, outreach), reminders and medicine
                    adherence, morning and evening check-ins
memory/             long-term memory store, ranking, nightly summary
notify/             Web Push; outreach (Twilio WhatsApp/SMS/voice, Amazon SNS SMS, Amazon Connect
                    calls); SNS ops topic; inbound WhatsApp/SMS replies
documents/          prescriptions: Textract reading, Comprehend Medical medicines, timing parser
analytics/          de-identified daily impact rows in Aurora Serverless v2 (RDS Data API)
escalation/         Step Functions task handlers, lifecycle, reply tokens
scoring/            deterministic gate + LLM judge
voice/              Sarvam STT/TTS, Polly and Transcribe fallbacks, language handling
store/repo.py       DynamoDB single-table repository
impact.py           30-day impact numbers from real records
lambda_worker.py    EventBridge sweep handler
lambda_escalation.py Step Functions task handler
lambda_connect.py   Amazon Connect contact-flow target ("press 1")
scripts/            seed, secrets, reset a rehearsal day, live model smoke test
tests/              offline tests (moto DynamoDB; models, push and Step Functions faked)
```

## Routes

| Route | Who | Purpose |
|---|---|---|
| `GET /suraksha/state` | any | Shared state (family never get her transcript) |
| `POST /suraksha/parent/text`, `/parent/audio` | parent | A turn from the tablet (`reply_to` to answer a message) |
| `POST /suraksha/companion/start`, `/im-okay`, `/tts` | parent | Open a conversation, "I'm okay", speech |
| `GET /suraksha/parent/reminders`; `POST …/{id}/taken`; `DELETE …/{id}` | parent | Medicines and reminders |
| `GET /suraksha/parent/memories`; `DELETE …/{id}` | parent | What Suraksha remembers |
| `GET /suraksha/parent/audit`, `/parent/consent`; consent confirm/revoke | parent | Privacy |
| `GET /suraksha/proactive/pending`; `POST …/{id}/ack` | any | Messages Suraksha starts |
| `GET /suraksha/dashboard`, `/alerts/{id}`; `POST /family/ask`, `/family/note`, `/family/location` | family | Family view, questions, notes, nearest-family opt-in |
| `GET /suraksha/impact` | any | 30-day impact numbers |
| `POST /suraksha/prescriptions`; `GET …/{id}` | parent, children | Read a prescription; poll a PDF still being read |
| `POST /suraksha/parent/prescriptions/{id}/confirm` | parent | Her yes / no (optionally keeping some medicines) |
| `GET /suraksha/escalations/{id}`, `…/handoff`; `POST …/reply`, `/escalations/reply` | family | Respond to an escalation |
| `POST /suraksha/watch`, `/watch/voice`; `GET /watch/pending` | watch (device key) | Signals, voice turns, proactive messages |
| `GET /suraksha/guard/call` | guard handset (device key) | Rings while a guard is being asked |
| `POST /suraksha/twilio/voice/ack`, `/twilio/inbound`, `/twilio/status` | Twilio (signed) | Press 1, WhatsApp/SMS replies, delivery receipts |
| `GET /health`, `/health/deep` | public | Liveness; model chain, STT and outreach mode |

## Develop

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
python -m pytest -q
ruff check . && ruff format --check . && mypy .
uvicorn app:app --reload --port 8002
python scripts/seed.py                                  # Amma, family, medicines, labelled baseline
```

With `SURAKSHA_DEV_TOOLS=1`, requests may send `X-Dev-Member: parent | rahul | priya | …` instead of
a JWT, and `POST /suraksha/dev/sweep` runs the one-minute sweep on demand.

Before a rehearsal: `python scripts/reset_day.py --yes` clears today's live items and keeps the
profile, family, reminders, rules, memories and history. `python scripts/smoke_bedrock.py` checks
every model schema against the live provider chain.

## Outreach

Providers per channel: WhatsApp is Twilio; SMS is Twilio or Amazon SNS (`SURAKSHA_SMS_PROVIDER=sns`,
with `SNS_ENTITY_ID` / `SNS_TEMPLATE_ID` for India's DLT rules); calls are Twilio or Amazon Connect
(`SURAKSHA_VOICE_PROVIDER=connect`, `CONNECT_INSTANCE_ID`, `CONNECT_CONTACT_FLOW_ID`).
`SURAKSHA_OUTREACH_MODE=auto` sends live when a channel's provider is configured and otherwise records a
**dry run**: the exact request is built and logged, nothing leaves, and the attempt is stored as
`simulated`. Set `PUBLIC_API_URL` so Twilio can call back; the inbound and status webhooks reject
anything without a valid Twilio signature.
