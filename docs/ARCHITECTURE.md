# Architecture

Suraksha is three clients — a Wear OS watch, the parent's tablet and the family's phones — talking
to one Python API on AWS Lambda. Everything that decides what happens (who is contacted, when, what
they may be told) is ordinary code with tests; the language model is used for language and
judgement only.

```
Galaxy Watch ──device key──┐
Parent tablet ──Cognito JWT─┼─► API Gateway (HTTP API, JWT authorizer, throttling)
Family phones ──Cognito JWT─┘            │
                                         ▼
                        Lambda: FastAPI behind the Lambda Web Adapter
                          ├─ companion agent (Strands) → Bedrock Nova → second region → OpenAI
                          ├─ ConsentGuard hook → Cedar → audit row
                          ├─ Sarvam Saaras STT · Sarvam Bulbul TTS (Polly / Transcribe fallback)
                          └─ DynamoDB single table
EventBridge (1 min) ─► Worker Lambda: reminders, medicine follow-ups, wake window, investigation
                       timeouts, evening check-in, nightly summary
Step Functions (STANDARD, waitForTaskToken) ─► Escalation Lambda: ask contact → next → neighbour
                       → notify all → failsafe
Outreach: Web Push (VAPID) · Twilio WhatsApp · SMS (Twilio or Amazon SNS) · calls (Twilio, or
          Amazon Connect contact flow → "press 1" Lambda) ─► answers back to the API
Documents: photo/PDF → S3 (7-day lifecycle) → Amazon Textract (TABLES, FORMS) → Comprehend Medical
Analytics: nightly de-identified row per family → Aurora Serverless v2 (RDS Data API, opt-in)
Ops: CloudWatch metrics and alarms → SNS ops topic · X-Ray traces · SQS DLQ for the worker
     · AWS Backup daily · DynamoDB PITR
```

## The agent

`agents/companion.py` is the only voice she hears. One Strands agent per turn, with these tools,
every one checked by Cedar before it runs (`policy/hook.py`):

| Tool | What it does |
|---|---|
| `create_reminder`, `list_reminders`, `cancel_reminder`, `snooze_reminder` | Time, weekly or "after I wake up" reminders; medicines are a category of their own |
| `mark_medicine_taken` | Records a dose once per day, from whichever device heard it |
| `confirm_prescription` | Her yes or no to the medicines read from a prescription |
| `send_message_to_family` | In-app message plus WhatsApp (SMS fallback) to a child or neighbour |
| `remember`, `recall_memory`, `forget_memory` | Long-term memory she can read and delete |
| `set_privacy_rule` | Drafts a Cedar `forbid` rule from a fixed template; she confirms |
| `recall_recent_days` | Her last few days, including the nightly summaries |

Tools record what they actually did in `RunEffects`; the orchestrator speaks fixed confirmations
from those effects, so what she hears always matches what was saved. The model's own line follows
only as "what comes next".

Context for each turn: today's unconfirmed medicines, the twelve most relevant memories (ranked by
importance, recency, word overlap and upcoming dates — `memory/rank.py`), the last three day
summaries, the last eight turns, and notes for wrist mode, a message she is answering, a pending
privacy rule or an open investigation.

Deterministic paths, on purpose:

- **The fall** (`agents/fall.py`) — the question, the reading of her answer and the "who is coming"
  sentence are fixed words: no model latency between a fall and the phone ringing.
- **The wrist check-in offline** (`agents/checkin.py`) — used only when no model can answer.
- **Her yes/no to the neighbour question** — read with the same keyword check.

## Escalation

1. A trigger — a fall she says she can't get up from, silence after being asked, or words the gate
   and judge consider serious (`scoring/`) — produces an alert and a tier decision in code
   (`policy/tiers.py`).
2. `escalation/service.start` takes a per-parent lock and starts the Step Functions execution.
3. `escalation/steps.init` orders contacts: the child whose phone is nearest right now
   (`core/nearby.py`) first after a fall; on-site people first in a critical event; otherwise children
   in order.
4. `ask_contact` stores the task token, then reaches the person: push with accept/decline buttons,
   WhatsApp with "Reply YES" and a link, and — for the guard, the nearest child after a fall, or any
   high-severity ask — a phone call whose "press 1" posts back. All four resolve the same token,
   single-use.
5. Timeouts move to the next contact; after the children, the parent is asked about the neighbour
   (Cedar permits the neighbour only with her yes, or in a critical event when nobody answered);
   finally everyone is told, with 112.

## Prescriptions

`documents/`: a photo or one-page scan up to 5 MB is read synchronously with Textract
`AnalyzeDocument`; a PDF or larger file is staged in S3 and read with `StartDocumentAnalysis`, and the
one-minute sweep collects it. `TABLES` and `FORMS` are requested because Indian prescriptions are often
a table. The page text goes to Comprehend Medical `DetectEntitiesV2`; medicines below
`MEDICINE_MIN_CONFIDENCE` (0.75) are dropped. `documents/medicines.py` reads timings — `1-0-1`,
`½-0-½`, OD/BD/TDS/QID, HS, SOS (no reminder), "after breakfast", सुबह/रात — and never guesses one it
cannot read. The proposal is spoken on her tablet and watch; only her yes (button, voice, or the
companion's `confirm_prescription`) creates daily or weekly medicine reminders and a health memory.
Only the proposal is stored; the file expires from S3 within 7 days.

## Programme-wide impact

`analytics/warehouse.py`: after midnight the worker upserts yesterday's numbers for its family into
`daily_impact` on Aurora Serverless v2 through the RDS Data API — no driver, no VPC for the Lambda,
fully isolated database subnets. The family is a keyed HMAC (`family_ref`); no names, phone numbers,
words or medicine names leave DynamoDB. `scripts/impact_report.py` aggregates across families.

## Data model (DynamoDB, one item per fact)

`pk = PARENT#{id}`; `sk` prefixes:

| Prefix | Item |
|---|---|
| `PROFILE`, `MEMBER#{id}` | Profile (home location, baseline), family roster (phone, channels, shared distance) |
| `DAY#{date}` | Wake, check-in, mood, reminders done, nightly summary |
| `TURN#{at}#{id}` | Conversation turns (30-day TTL) |
| `MSG#{id}` | Proactive messages per audience (tablet and watch copies), claimed once |
| `REMINDER#{id}`, `FOLLOWUP#{id}`, `ADHERENCE#{date}#{reminder}` | Reminders, medicine follow-ups, doses taken / missed / snoozed |
| `MEMORY#{id}` | Long-term memories |
| `CONSENT#{id}`, `AUDIT#{at}#{id}` | Her Cedar rules and every allow/deny decision |
| `ALERT#…`, `INVESTIGATION#{id}`, `ESC#{id}`, `ESC_ACTIVE` | Alerts, ask-her-first windows, escalations and the per-parent lock |
| `OUTREACH#{at}#{id}`, `OUTREACH_REF#{sid}` | Every WhatsApp/SMS/call attempt (provider, real or dry run) and its delivery status |
| `PRESCRIPTION#{id}` | A prescription read: the proposed medicines and her decision (never the page) |
| `SIGNAL#…`, `DEDUPE#…`, `PUSH#…` | Watch signals, idempotency guards, push subscriptions |

`gsi1` schedules due work: `DUE_REMINDER`, `DUE_FOLLOWUP`, `DUE_INVESTIGATION`, and pending messages
per audience.

## Resilience

- **Models:** cross-region inference profile → adaptive retries → the same turn in
  `BEDROCK_FAILOVER_REGION` (regional failures only) → the backup provider. If everything fails the
  API returns `llm_unavailable` and the apps say so; the wrist check-in falls back to its script and
  a medicine "yes" is still recorded.
- **Escalation:** a missing workflow never silences family — without Step Functions the nearest
  person is reached directly and every child is told. Workflow errors go to a failsafe that notifies
  everyone and releases the lock.
- **Idempotency:** messages are created once per `related_id`; outreach happens only when the message
  is new; reply tokens are single-use and versioned.
- **Visibility:** `LLMError`, `LLMDegraded`, `OutreachFailed`, API errors, failed escalations and the
  worker DLQ all raise CloudWatch alarms to the SNS ops topic; escalation starts, the failsafe and
  every refused send are also published to that topic directly.

## Security

- Cognito JWTs are verified at API Gateway; the watch and guard handset use a device key; push
  notification buttons, phone replies and Connect calls carry short-lived, single-use HMAC tokens;
  Twilio webhooks are verified with Twilio's signature; only the Connect instance may invoke the
  acknowledgement Lambda.
- Secrets live in one Secrets Manager bundle; nothing secret is in the repository.
- Cedar evaluation fails closed: any error is a deny, and is audited.
