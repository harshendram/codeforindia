<div align="center">

# Suraksha · सुरक्षा

### Agentic, consent-first care for India's aging parents

**A voice companion on her wrist and her tablet that remembers, reminds, acts on her behalf, and — when she falls — gets the right person to her door. In her language, on her terms.**

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-0f766e.svg)](LICENSE)
[![Code for a Billion 2026](https://img.shields.io/badge/Code_for_a_Billion-Bharat_Agentic--AI_Hackathon_2026-c2410c.svg)](https://codeforindia.org/hackathon)
[![Impact area](https://img.shields.io/badge/Impact_area-06_Health-be123c.svg)](#built-for-code-for-a-billion)
[![Tests](https://img.shields.io/badge/tests-239_passing-15803d.svg)](#quality-and-testing)
[![Python](https://img.shields.io/badge/Python-3.11+-3776ab.svg?logo=python&logoColor=white)](suraksha/pyproject.toml)
[![Next.js](https://img.shields.io/badge/Next.js-15-000000.svg?logo=nextdotjs&logoColor=white)](web/package.json)
[![Wear OS](https://img.shields.io/badge/Wear_OS-Kotlin_+_Compose-4285f4.svg?logo=wearos&logoColor=white)](wear-os/README.md)
[![AWS CDK](https://img.shields.io/badge/AWS-CDK_Serverless-ff9900.svg)](infra/suraksha_stack.py)
[![Amazon Bedrock](https://img.shields.io/badge/Amazon_Bedrock-Nova_2_Lite-232f3e.svg)](#how-the-agent-works)
[![Strands Agents](https://img.shields.io/badge/Strands-Agents-6d28d9.svg)](#how-the-agent-works)
[![Cedar](https://img.shields.io/badge/Policy-Cedar-0369a1.svg)](#privacy-safety-and-responsible-ai)
[![Quality](https://img.shields.io/badge/quality-ruff,_mypy,_ESLint-d7ff64.svg)](#quality-and-testing)

[Hackathon fit](#built-for-code-for-a-billion) ·
[The problem](#the-problem) ·
[Screenshots](#screenshots) ·
[How the agent works](#how-the-agent-works) ·
[Architecture](#architecture) ·
[Try it in 2 minutes](#quick-start-no-aws-account-needed) ·
[Impact](#proven-impact) ·
[Contributing](CONTRIBUTING.md)

<br/>

<img src="docs/screenshots/landing-hero.png" alt="Suraksha landing page: helps families care without watching" width="900"/>

<br/>

> *Most days, Suraksha says nothing at all. That's the point.*

</div>

---

## At a glance

| | |
|---|---|
| **Who it serves** | India's ~149 million people over 60 — especially the ones living alone or with only a spouse — and the children who worry about them from another city. |
| **What it is** | An **AI agent** on a Galaxy Watch and a home tablet. It talks with her in **Hindi and 10 other Indian languages**, keeps her **medicines** on track, **reads her prescriptions**, **remembers** what matters to her, sends **WhatsApp** messages for her, and when the watch detects a **fall**, asks her first and then **rings the family member who is actually nearest**. |
| **Why it is agentic** | It perceives (watch signals, her voice, the clock), decides (autonomy tiers in code), and **acts through tools** — reminders, messages, calls, memory, privacy rules — on its own initiative, every action checked by **Cedar** policy first and written to an audit log she can read. |
| **Why it is safe** | **Ask her first.** Safety decisions are made in code, not by the model. Policy fails closed. If a channel isn't configured, it says *dry run* — never "delivered". |
| **Where it runs** | **AWS, fully serverless**, one CDK stack: Amazon Bedrock (Nova 2 Lite) · Lambda · API Gateway · DynamoDB · Step Functions · EventBridge · Textract · Comprehend Medical · SNS · Connect · Aurora Serverless v2 · Cognito · S3 · Polly · Amplify. |
| **Open source** | **Apache-2.0**, built to be adopted by NGOs, state health programmes and eldercare startups as a digital public good. 239 offline tests; ruff, mypy and ESLint clean. |

## Contents

- [Built for Code for a Billion](#built-for-code-for-a-billion)
- [The problem](#the-problem)
- [Meet Amma](#meet-amma)
- [A day with Suraksha](#a-day-with-suraksha)
- [Screenshots](#screenshots)
- [Features](#features)
- [How the agent works](#how-the-agent-works)
- [Architecture](#architecture)
- [AWS services and why each one](#aws-services-and-why-each-one)
- [Bharat-first by design](#bharat-first-by-design)
- [Privacy, safety and responsible AI](#privacy-safety-and-responsible-ai)
- [Proven impact](#proven-impact)
- [Tech stack](#tech-stack)
- [Repository structure](#repository-structure)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Deploy to AWS](#deploy-to-aws)
- [API reference](#api-reference)
- [Data model](#data-model)
- [Quality and testing](#quality-and-testing)
- [Operations and observability](#operations-and-observability)
- [Security](#security)
- [Roadmap](#roadmap)
- [Contributing](#contributing) · [Team](#team) · [Acknowledgements](#acknowledgements) · [License](#license)

---

## Built for Code for a Billion

Suraksha is our submission to **Code for a Billion — the Bharat Agentic-AI Hackathon 2026** by **Code for India**, in impact area **06 · Health** (preventive care, elder safety, chronic-disease self-management). The hackathon asks for agentic AI that solves a real problem for Bharat at population scale, released as open source and deployed on the cloud. Here is how Suraksha answers each judging criterion:

| Criterion (25% each) | Suraksha's answer | Where to look |
|---|---|---|
| **Size of the problem** | 149 million Indians are over 60 today; about 347 million will be by 2050, when the elderly will outnumber children. Millions of them age at home while their children work in other cities. | [The problem](#the-problem) |
| **Severity** | One in eight older Indians fell in two years; one in ten falls repeatedly. A fall nobody hears about for hours turns an injury into a crisis. Missed BP and diabetes doses do quieter damage every day. | [The problem](#the-problem) |
| **Quality of the solution** | A real multi-agent system (Strands Agents on Amazon Bedrock) with tool use, long-term memory and proactive behaviour; deterministic safety paths; Cedar policy on every action; resilient model chain; production AWS infrastructure as code; 239 tests. | [How the agent works](#how-the-agent-works) · [Architecture](#architecture) · [Quality](#quality-and-testing) |
| **Proven impact** | Impact is **measured from the system's own records**, never typed in: adherence, falls and how they ended, minutes to a family answer, messages by channel. A de-identified warehouse aggregates every deployed family for an NGO or health programme. | [Proven impact](#proven-impact) |

**Submission checklist**

- [x] Open source under **Apache-2.0** ([LICENSE](LICENSE), [NOTICE](NOTICE))
- [x] **Cloud-deployable**: one AWS CDK stack and a one-command deploy script ([Deploy to AWS](#deploy-to-aws))
- [x] **Agentic AI**: tool-using agents that act, remember and start conversations, under explicit policy
- [x] **Bharat-first**: voice-first, 11 Indian languages, WhatsApp, Indian prescription notation, India's DLT SMS rules, 112
- [x] Public repository with documentation: this README, [architecture](docs/ARCHITECTURE.md), [API runbook](suraksha/README.md), [watch guide](wear-os/README.md), [contributing guide](CONTRIBUTING.md), [security policy](SECURITY.md)

---

## The problem

**Size.** India had about **149 million people aged 60+ in 2022 (10.5% of the population)**, projected to reach **about 20.8% — roughly 347 million — by 2050**, when older people will outnumber children ([UNFPA & IIPS, *India Ageing Report 2023*](https://india.unfpa.org/sites/default/files/pub-pdf/iar_2023_rgb_web.pdf); [coverage](https://www.thenationalnews.com/world/asia/2023/09/28/india-un-elderly-population/)). Migration for work means a growing share of them live alone or with only a spouse, with children hours away.

**Severity.** In the Longitudinal Ageing Study in India (LASI Wave 1, 2017–18), **12.5% of adults over 60 reported a fall in the previous two years** ([Barik et al., 2022](https://pmc.ncbi.nlm.nih.gov/articles/PMC9746100)), and another analysis found **9.8% had fallen repeatedly** ([Pengpid & Peltzer, 2022](https://link.springer.com/10.1186/s12877-022-03158-5)). The fall is often not what does the most harm. Lying on the floor for hours before anyone notices is. Chronic conditions like hypertension and diabetes depend on daily medicines that are easy to forget and hard for a distant child to check.

**What exists doesn't fit.**

| Today's option | Why it fails an Indian parent |
|---|---|
| CCTV cameras and always-on dashboards | Take away her dignity and privacy; someone still has to be watching. |
| Panic buttons and SOS pendants | Help only if she can reach one, remembers it, and wants to "make a fuss". |
| Family WhatsApp groups | Depend on someone noticing silence; nobody knows who is closest right now. |
| Pill-box alarms and reminder apps | Ring and forget; no follow-up, nobody knows a dose was missed, English-only screens. |
| Call-centre eldercare services | Expensive, not available outside big cities, and not in her language at 2 a.m. |

**Why now.** Smartwatches with accelerometers are affordable. Speech models now understand Hindi-English code-mix and other Indian languages. WhatsApp is already how Indian families talk. And agentic AI can do more than chat: it can take actions on someone's behalf — provided it is held to strict rules about what it may do, which is what Suraksha is built around.

---

## Meet Amma

> **Amma**, 72, lives in Bengaluru. She speaks Hindi, takes a blood-pressure tablet in the morning and a sugar tablet at night, and has a bad knee on cold mornings. Her son **Rahul** and daughter **Priya** live in other cities. **Sunita aunty** next door has her spare key. There is a **security guard** downstairs.

She wears a Galaxy Watch and keeps a tablet by her chair. She never has to open an app: she talks.

## A day with Suraksha

| Time | What happens | Who hears about it |
|---|---|---|
| **06:52** | The watch notices she is up and moving. | Nobody. Nothing is wrong. |
| **07:30** | Morning check-in, in Hindi: *"कल आप थोड़ी थकी हुई थीं — आज कैसा लग रहा है?"* It remembers yesterday's mood and that grandson Aarav has a board exam on Monday. | Only her. |
| **09:00** | Her tablet and her watch say it's time for the BP tablet. She says *"हाँ, ले ली"* on her wrist. | Recorded once, however many devices heard it. |
| **11:40** | *"राहुल को WhatsApp कर दो कि शाम को फ़ोन करे।"* The companion sends it, and she hears which route it took. | Rahul, on WhatsApp and in his app. |
| **14:10** | Rahul photographs her new prescription. Suraksha reads it and asks her: *"Shall I remind you to take Amlodipine at 09:00 and 21:00?"* She says yes. | Only her yes creates reminders. |
| **16:20** | The watch detects a fall. It asks her, out loud, on her wrist. She says she's fine. | Nobody: she answered. |
| *(if she couldn't get up)* | Suraksha finds who is **nearest right now**, rings them ("press 1 if you can go"), messages the others, and keeps going down the list until someone accepts — then 112. | The nearest child first, then the rest, then a neighbour only with her consent. |
| **21:20** | The sugar tablet is still unconfirmed 20 minutes after its time, so it asks her again. An hour later it records a miss. | **One** child, only if she allows health updates to them. |
| **22:30** | A nightly summary of her day, plus anything worth remembering. | Kept for her; family never see it. |
| **00:30** | One de-identified row of numbers for the programme dashboard. | No names, no words, no medicines. |

---

## Screenshots

> Captured from the local demo (`python suraksha/scripts/demo_local.py` + `npm run dev`), which seeds a believable day for Amma. All names and numbers in them are demo data.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/family-home.png" alt="Family home: calm status, wake-time routine model, check-in history, notes, nearest-family opt-in, prescription upload, what you can see"/></td>
    <td width="50%"><img src="docs/screenshots/impact.png" alt="Impact page: check-ins, medicine adherence, falls, time to a family answer, messages by channel"/></td>
  </tr>
  <tr>
    <td><b>Family home</b> — "Boring is good." Her wake time against her own 14-day routine, what Suraksha checked in about and why, a note she'll hear read aloud, opt-in "be the one called when you're closest", prescription upload, and exactly what this child may see.</td>
    <td><b>Impact</b> — what Suraksha actually did in the last 30 days, counted from its own records: medicine adherence, falls and how they ended, median minutes to a family answer, messages sent (dry runs shown separately).</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/privacy.png" alt="Parent privacy page in Hindi: her rules, what Suraksha remembers with forget buttons, full audit of every allow and deny"/></td>
    <td><img src="docs/screenshots/parent-tablet.png" alt="Parent tablet: Suraksha in Hindi, today's medicines, the prescription to confirm"/></td>
  </tr>
  <tr>
    <td><b>Her privacy, in her language</b> — the rule she set by voice (<i>"Priya won't be told about my health, except in an emergency"</i>), every memory with a "forget" button, and the full record of every time Suraksha shared or refused.</td>
    <td><b>Amma's tablet</b> — voice-first, in Hindi: talk, today's medicines, a prescription waiting for her yes, and the messages Suraksha starts.</td>
  </tr>
</table>

---

## Features

### 1. A companion that acts, not just chats

Every turn of hers — on the tablet or the watch, typed or spoken — goes to one **companion agent** (Strands Agents on Amazon Bedrock Nova 2 Lite). It has **real tools** and uses them:

| She says | Tool the agent calls | What actually happens |
|---|---|---|
| *"राहुल को WhatsApp कर दो कि शाम को फ़ोन करे"* | `send_message_to_family` | In-app message **and** WhatsApp (SMS fallback) to Rahul; she hears the route it really took |
| *"मुझे रोज़ रात 9 बजे शुगर की गोली याद दिलाना"* | `create_reminder` | A daily **medicine** reminder, spoken on tablet and watch |
| *"कौन-कौन सी दवाएँ बाकी हैं?"* | `list_reminders` | Today's due medicines, read back |
| *"दस मिनट बाद याद दिलाना"* / *"वो वाला बंद कर दो"* | `snooze_reminder` / `cancel_reminder` | Exact reminder, by id |
| *"हाँ, ले ली"* | `mark_medicine_taken` | Dose recorded once per day, whichever device heard it |
| *"हाँ, ये दवाएँ लगा दो"* | `confirm_prescription` | Medicine reminders created from a prescription — only after her yes |
| *"याद रखना, आरव का पेपर सोमवार को है"* | `remember` / `recall_memory` / `forget_memory` | Long-term memory she can read and delete |
| *"प्रिया को मेरी तबीयत के बारे में मत बताना"* | `set_privacy_rule` | A Cedar `forbid` rule from a fixed template, confirmed by her |
| *"पिछले हफ़्ते मैं कैसी थी?"* | `recall_recent_days` | Her last few days, including nightly summaries |

What she hears is built from what the tools **actually did** (`RunEffects`), not from what the model claims, so the confirmation always matches the database.

### 2. Fall detection that gets the right person to her door

- **On the watch** (`FallDetector.kt`): a three-part detector — free fall *or* a hard impact after a still arm, the impact itself, and **stillness afterwards** — running all day in a foreground service. A hand hitting a table is not a fall.
- **Ask her first**, out loud, on her wrist: *"लगता है आप गिर गई हैं। क्या आप उठ सकती हैं?"* The fall path is **deterministic** — fixed words, keyword reading of her answer — so no model latency sits between a fall and a phone ringing.
- **Nearest family, really.** Children opt in to sharing their **distance** from her home (never their coordinates); stale readings are ignored. After a fall, whoever is closest *right now* is rung first.
- **A phone that rings**, not a notification found later: a Twilio or **Amazon Connect** call — *"press 1 if you can go"* — plus WhatsApp/SMS with a reply-YES link and a Web Push with accept/decline buttons. All of them resolve the same single-use token.
- **Escalation chain** (AWS Step Functions): the next child after a timeout → the neighbour, **only with her yes** (or in a critical event when nobody answered) → everyone, with **112**.
- **Hand-off screen** for whoever accepts: what happened, in the order someone walking through the door needs it — filtered by Cedar, so a neighbour sees the emergency and not her medicines.

### 3. Medicines: reminders, follow-ups, adherence

- Daily, weekly, one-off and "after I wake up" reminders; **medicine** is its own category.
- Spoken on the **tablet and the watch** at the same moment; acknowledging on one device clears the other.
- **Follow-up loop:** 20 minutes after a dose is due and unconfirmed, she is asked again; after an hour it is recorded as **missed**, and **one** child is nudged, **only** if her privacy rules allow health updates to that child.
- Per-dose **adherence records** (`taken` / `missed` / `snoozed`) feed the impact numbers.

### 4. Prescriptions read by AI, confirmed by her

- A child (or she) uploads a **photo or PDF** of the prescription.
- **Amazon Textract** `AnalyzeDocument` with `TABLES` and `FORMS` reads it, because Indian prescriptions are usually tables. PDFs and larger files go through S3 and `StartDocumentAnalysis`.
- **Amazon Comprehend Medical** `DetectEntitiesV2` finds each medicine, strength and frequency; anything under 0.75 confidence is dropped.
- A timing parser built for **Indian notation**: `1-0-1`, `½-0-½`, OD/BD/TDS/QID, HS, SOS (no reminder), "after breakfast", सुबह / रात. It never guesses a timing it cannot read.
- She hears the proposal; **only her yes** creates the reminders. The page itself is never stored, and the uploaded file expires from S3 within 7 days.

### 5. Proactive conversations — only when there's a reason

- **Morning check-in** that follows up on yesterday (mood, an unwell report) and on upcoming events from memory.
- **Not up by her usual time** (her own wake window, plus a grace period): Suraksha checks with **her** first; family are involved only if she doesn't answer.
- **Evening check-in** only if she hasn't talked today or a medicine is still pending; it names the real thing.
- **Nightly summary** of her day for continuity beyond the last few turns.
- Each of these is **deduplicated per day**, so a retried sweep never nags her twice.

### 6. Long-term memory she controls

- One record per fact: person, preference, health, routine, place, event — with importance and an optional "until" date.
- The **twelve most relevant** memories go into each turn, ranked deterministically by importance, recency, word overlap and upcoming dates. There's no vector database: a person's memory is small, and the ranking can be tested and explained. Hindi words aren't split at their vowel signs.
- She sees every memory on her privacy page and can **forget** any of them. Family never see them.

### 7. A calm family app

- **"Boring is good."** Wake time against her own routine, whether she talked to Suraksha, reminders done — and nothing else unless something is actually different.
- **Ask Suraksha** (*"Did she sleep okay?"*): a separate family Q&A agent answers **only** from records its tools returned this turn — a deterministic verifier rejects anything else — or says "not sure" / "she keeps that private".
- **Send her a note**; she hears it read aloud in her language. A WhatsApp or SMS reply to one of Suraksha's messages reaches her the same way.
- **Timeline** of every alert and coordination step, never her conversations.
- Installable **PWA** with Web Push (VAPID).

### 8. Privacy she sets by voice

- Rules like *"don't tell Priya about my health, except in an emergency"* become **Cedar policies** from a **fixed template** — the model never writes policy.
- Every tool call by every agent is authorised by Cedar first (`ConsentGuard` hook). Unknown tools and evaluation errors are **denied**.
- Every allow and deny is written to an **audit log** she can read, in Hindi.
- **Safety cannot be switched off**: if she may be in danger, her children will be told. The consent screen says so.

### 9. Outreach on the channels India uses

| Channel | Providers | Notes |
|---|---|---|
| **WhatsApp** | Twilio | "Reply YES" accepts an escalation; any other reply is relayed to her as a note |
| **SMS** | Twilio or **Amazon SNS** | SNS sends the **DLT** entity and template ids that Indian numbers need |
| **Voice calls** | Twilio (TwiML) or **Amazon Connect** | "Press 1" posts back to the API / the Connect contact-flow Lambda |
| **Web Push** | VAPID | Accept/decline buttons on the notification |

Without credentials, every send runs as a **recorded dry run**. The exact request is built and logged, nothing leaves, and the attempt is stored as `simulated`. It is never reported as delivered.

### 10. Impact, measured

- `/impact` for the family: 30-day numbers counted from records.
- **Aurora Serverless v2** warehouse for an NGO running many deployments: one **de-identified** row per family per night. See [Proven impact](#proven-impact).

### 11. Wear OS watch app

- Kotlin + Jetpack Compose for Wear OS; a **foreground service** keeps fall and wake detection armed all day.
- Polls the API every 60 s for messages Suraksha starts (medicine reminders, check-ins), **vibrates, speaks and listens**.
- Voice turns go to the companion in "wrist mode": short, at most three turns, about her actual due medicines. If no model can answer, a scripted check-in takes over.
- Heart rate and steps through Health Services; optional SpO₂ on Samsung devices.

### 12. Guard handset — no app, no login

The security guard downstairs has no app and no login. When Suraksha decides someone must go *now* and the guard is the fallback, a device-keyed page on the guard's phone rings. The guard learns that she may be hurt and where she is — **never what is wrong with her**. Cedar decides that, too.

---

## How the agent works

```mermaid
flowchart LR
  subgraph Perceive
    W[Watch signals<br/>fall · wake · steps]
    V[Her voice<br/>Sarvam STT]
    CL[The clock<br/>EventBridge · 1 min]
    FAM[Family<br/>notes · questions · YES]
  end
  subgraph Decide
    G[Deterministic gate<br/>+ LLM judge]
    T[Autonomy tiers<br/>in code]
    AG[Companion agent<br/>Strands + Bedrock Nova]
  end
  subgraph Act
    TO[Tools<br/>reminders · messages · memory · rules]
    ESC[Escalation<br/>Step Functions]
    OUT[WhatsApp · SMS · calls · push]
  end
  P{{Cedar<br/>ConsentGuard}}
  AU[(Audit log<br/>she can read)]
  W --> G --> T
  V --> AG
  CL --> AG
  FAM --> AG
  T --> ESC
  AG --> P --> TO
  ESC --> P
  P --> OUT
  P --> AU
```

### A small team of specialised agents

| Agent / model role | Job | Guard-rails |
|---|---|---|
| **Companion** (`agents/companion.py`) | Her only voice. Tool-using Strands agent with memory, due medicines, recent days and situation notes in context. | Every tool through Cedar; spoken confirmations come from tool effects |
| **Family Q&A** (`agents/family_qa.py`) | Answers a child's question from records. | The **asking child** is the Cedar principal; a verifier rejects answers citing records no tool returned |
| **Deviation judge** (`scoring/judge.py`) | Decides whether a day is unusual enough to involve family. | Runs only behind a cheap **deterministic gate**; the judge informs, policy decides |
| **Hand-off writer** (`agents/handoff.py`) | Writes the screen for the person on their way. | Facts from records, each line authorised by Cedar; the model only joins sentences |
| **Day summary** (orchestrator) | Nightly summary and missed memories, as a typed schema. | Structured output; deduplicated against existing memories |

### What the model does, and what code does

| The model decides | Code decides |
|---|---|
| How to say it, in her language | **Whether** family are contacted, and who first |
| Which tool fits what she said | Whether that tool may run (Cedar) |
| A day's summary, a judgement of "unusual" | The autonomy tier, the severity, timeouts |
| The sentences of a hand-off | The facts in it, and who may read each one |
| — | **Everything after a fall**: fixed words, keyword answer reading, the call |

### Autonomy tiers (`policy/tiers.py`)

| Tier | Meaning | Example |
|---|---|---|
| **1 · Ask her first** | Suraksha checks in with her itself; family are not involved. | She's 20 minutes past her usual wake time |
| **2 · Coordinate family** | The escalation workflow starts, with a severity that sets who is called. | She doesn't answer; she says she's unwell; she can't get up after a fall (critical) |
| **Needs her yes** | Suraksha drafts, she confirms. | A privacy rule, contacting the neighbour, reminders from a prescription |

### Resilient model chain

Amazon Bedrock **Nova 2 Lite** through a cross-region inference profile → adaptive retries → the same turn in a **second Bedrock region** (regional failures only) → **OpenAI** as backup. If every provider fails, the API returns `llm_unavailable` and the apps say so. The wrist check-in falls back to its script, and a medicine "yes" is still recorded. `LLMError` and `LLMDegraded` metrics raise CloudWatch alarms.

---

## Architecture

```mermaid
flowchart LR
  subgraph Devices
    W[Galaxy Watch<br/>Wear OS · fall · wake · voice]
    T[Parent tablet<br/>Next.js PWA]
    F[Family phones<br/>PWA + WhatsApp]
    GH[Guard handset]
  end
  W -- device key --> G
  GH -- device key --> G
  T -- Cognito JWT --> G
  F -- Cognito JWT --> G
  G[API Gateway<br/>HTTP API · JWT authorizer] --> A[Lambda · FastAPI<br/>Lambda Web Adapter]
  A --> C[Companion + family agents<br/>Strands · Bedrock Nova]
  C --> P{Cedar<br/>ConsentGuard}
  P --> D[(DynamoDB<br/>single table · PITR)]
  A --> V[Sarvam STT / TTS<br/>Polly · Transcribe fallback]
  E[EventBridge · 1 min] --> K[Worker Lambda<br/>reminders · follow-ups · check-ins · summary]
  K --> D
  K -. failures .-> DLQ[(SQS DLQ)]
  A --> S[Step Functions<br/>waitForTaskToken]
  S --> X[Escalation Lambda]
  X --> O[Twilio WhatsApp · SMS · voice<br/>Amazon SNS SMS · Amazon Connect]
  X --> PU[Web Push]
  O -- YES / press 1 --> G
  A --> TX[Amazon Textract +<br/>Comprehend Medical]
  TX --> S3[(S3 · 7-day<br/>documents)]
  K --> AU[(Aurora Serverless v2<br/>de-identified impact)]
  A & K & X --> CW[CloudWatch alarms · X-Ray]
  CW --> SNS[SNS ops topic]
```

### When she falls

```mermaid
sequenceDiagram
  autonumber
  participant Watch
  participant API as Suraksha API
  participant Amma
  participant SFN as Step Functions
  participant Near as Nearest child
  participant Others as Other children
  Watch->>API: POST /suraksha/watch {fall}
  API->>Watch: fixed question, spoken on her wrist
  Watch->>Amma: "क्या आप उठ सकती हैं?"
  alt She says she's fine
    Amma->>Watch: "हाँ, ठीक हूँ"
    Watch->>API: voice answer
    API-->>Amma: "मैं यहीं हूँ" (resolved, nobody bothered)
  else She can't get up, or says nothing
    API->>API: tier 2, severity critical (code, not model)
    API->>SFN: start escalation (per-parent lock)
    SFN->>Near: phone call "press 1 if you can go" + WhatsApp + push
    SFN->>Others: WhatsApp / SMS
    Near->>API: presses 1 (single-use token)
    API->>SFN: task success: accepted
    API-->>Amma: "राहुल आ रहे हैं"
    API-->>Near: hand-off screen (Cedar-filtered)
  end
  Note over SFN: timeout: next child, then the neighbour (her yes),<br/>then everyone + 112
```

### A medicine dose

```mermaid
sequenceDiagram
  autonumber
  participant EB as EventBridge (1 min)
  participant Worker
  participant Tablet
  participant Watch
  participant Amma
  participant Child
  EB->>Worker: sweep
  Worker->>Tablet: "बीपी की गोली का समय"
  Worker->>Watch: same message (watch copy)
  alt She confirms
    Amma->>Watch: "हाँ, ले ली"
    Watch->>Worker: taken (other copy expires)
  else No answer after 20 min
    Worker->>Tablet: asks again
    Worker->>Watch: asks again
    Note over Worker: 60 min: recorded as missed
    Worker->>Child: one gentle nudge, only if Cedar allows health updates
  end
```

### A prescription

```mermaid
sequenceDiagram
  autonumber
  participant Rahul
  participant API
  participant Textract as Amazon Textract
  participant CM as Comprehend Medical
  participant Amma
  Rahul->>API: POST /suraksha/prescriptions (photo or PDF)
  API->>Textract: AnalyzeDocument TABLES, FORMS (or S3 + async for PDFs)
  Textract-->>API: lines, tables, key-values
  API->>CM: DetectEntitiesV2
  CM-->>API: medicines, strength, frequency (≥ 0.75)
  API->>API: Indian timing parser (1-0-1, BD, HS, SOS…)
  API->>Amma: "क्या मैं आपको Amlodipine 09:00 और 21:00 पर याद दिलाऊँ?"
  Amma->>API: yes (button, voice, or the companion's tool)
  API->>API: daily medicine reminders + a health memory
```

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (agent context, escalation steps, data model, resilience, security).

---

## AWS services and why each one

| Service | What Suraksha uses it for | Code |
|---|---|---|
| **Amazon Bedrock** (Nova 2 Lite) | Companion, family Q&A, judge, hand-off and summary models; cross-region profile plus second-region failover | `suraksha/llm/bedrock.py` |
| **AWS Lambda** + Lambda Web Adapter | The FastAPI app, the one-minute worker, escalation steps, the Connect "press 1" handler (arm64) | `suraksha/app.py`, `lambda_*.py` |
| **Amazon API Gateway** (HTTP API) | JWT authorizer, throttling, public routes for webhooks and the watch | `infra/suraksha_stack.py` |
| **Amazon DynamoDB** | Single-table store with TTLs, `gsi1` for due work, point-in-time recovery | `suraksha/store/repo.py` |
| **AWS Step Functions** | Escalation chain with `waitForTaskToken`, timeouts and a failsafe | `suraksha/escalation/` |
| **Amazon EventBridge** | One-minute sweep: reminders, follow-ups, wake window, check-ins, summaries, exports | `suraksha/lambda_worker.py` |
| **Amazon Textract** | Reading prescriptions (tables and forms), sync and async | `suraksha/documents/textract.py` |
| **Amazon Comprehend Medical** | Medicine entities from the prescription text | `suraksha/documents/medicines.py` |
| **Amazon S3** | Staging for PDFs and large photos, 7-day lifecycle | `infra/suraksha_stack.py` |
| **Amazon SNS** | India-compliant SMS (DLT ids); the operations alert topic | `suraksha/notify/aws_channels.py` |
| **Amazon Connect** | Outbound "press 1" calls through a contact flow and a Lambda | `infra/connect_flow.py`, `suraksha/lambda_connect.py` |
| **Amazon Aurora Serverless v2** (PostgreSQL, RDS Data API) | De-identified, programme-wide impact warehouse in isolated subnets | `suraksha/analytics/warehouse.py` |
| **Amazon Polly** / **Amazon Transcribe** | Text-to-speech and speech-to-text fallbacks | `suraksha/voice/` |
| **Amazon Cognito** | Sign-in for the parent tablet and family | `suraksha/auth.py` |
| **AWS Secrets Manager** | One runtime secrets bundle | `suraksha/core/secrets.py` |
| **Amazon CloudWatch** + **AWS X-Ray** | Metrics, alarms, traces | `suraksha/core/log.py` |
| **Amazon SQS** | Dead-letter queue for the worker | `infra/suraksha_stack.py` |
| **AWS Backup** | Daily backups kept 35 days | `infra/suraksha_stack.py` |
| **AWS Amplify Hosting** | The Next.js web app | `amplify.yml` |
| **AWS CDK** (Python) | All of the above as code | `infra/` |

---

## Bharat-first by design

- **Voice first, not screen first.** She never needs to read or type. Big type on the tablet, a watch that speaks.
- **Her language.** Sarvam **Saaras** speech-to-text handles Hindi-English **code-mix**; Sarvam **Bulbul** speaks **Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil, Telugu and Indian English**, with Amazon Polly (Kajal) as fallback. Romanised Hindi (*"theek hoon", "dawai"*) is recognised as Hindi. A mixed sentence is spoken back in Hindi, because English words survive an Indian voice better than the reverse.
- **WhatsApp, because that's where families are**, with SMS fallback and phone calls when it matters.
- **India's SMS rules**: Amazon SNS messages carry the **DLT** entity and template ids TRAI requires.
- **Indian prescriptions**: tables, `1-0-1`, BD/TDS, HS, SOS, "after food", सुबह / रात.
- **Indian households**: children in other cities, a neighbour with the spare key, a security guard downstairs — each with exactly the role and visibility they should have.
- **112** on every family screen and in the final escalation step.
- **Low cost to run**: serverless, pay-per-request; nothing runs when nothing is happening, which is most of the time.

---

## Privacy, safety and responsible AI

**Principles**

1. **Ask her first.** No alert reaches family until she has been asked and has not answered — minutes after a fall, a quarter hour for a late morning.
2. **She owns the rules.** Privacy rules are set by voice, rendered from fixed Cedar templates, confirmed by her, enforced on every tool call, and audited where she can read them.
3. **Conversations stay hers.** Family never see her transcript, memories or day summaries. Cedar forbids it for everyone but her.
4. **Location is a distance, not a dot on a map.** Children who opt in share only how far they are from her home; stale readings are ignored.
5. **Safety cannot be switched off.** If she may be in danger, her children will be told. She is told this up front.
6. **No invented answers, no faked actions.** If the model is down, the app says so. If a channel isn't configured, the send is a labelled dry run.
7. **Not a doctor.** Suraksha doesn't diagnose or recommend medicines. It only reminds her of what her prescription says, after she confirms.

**What a privacy rule looks like.** When she says *"प्रिया को मेरी तबीयत के बारे में मत बताना, बस इमरजेंसी में बताना"*, the agent fills a fixed template (`policy/templates.py`); after her confirmation this policy is enforced:

```cedar
@id("consent-01JD…")
forbid(principal == Family::"priya", action, resource)
when { resource in [Topic::"health"] } unless { context.severity == "critical" };
```

Base policies live in [`suraksha/policy/base.cedar`](suraksha/policy/base.cedar): her children get routine, mood, health and safety updates; a guard is contacted only in a critical emergency she cannot answer; a neighbour only with her yes; her conversations are never shared.

**Designed around India's Digital Personal Data Protection Act, 2023** *(design alignment, not a legal certification)*:

| Principle | How Suraksha does it |
|---|---|
| Consent, specific and revocable | Her rules by voice, confirmed by her, revocable on her privacy page |
| Purpose limitation | Each recipient sees only the topics Cedar permits for them |
| Data minimisation | Distance not coordinates; the prescription file is deleted within 7 days and only the medicine list is kept; conversation turns expire after 30 days; analytics rows hold numbers only |
| Transparency | Every allow/deny in an audit log she can read, in her language |
| Right to erasure | She can forget any memory and cancel any reminder |
| Security safeguards | Cognito, device keys, single-use HMAC tokens, signed webhooks, Secrets Manager, fail-closed policy |

---

## Proven impact

**Impact is measured, never typed in.** Every number Suraksha reports is counted from records it wrote while running:

| Metric | Definition | Source records |
|---|---|---|
| Days in use, check-ins | Live days (simulated baseline days excluded) with a check-in | `DAY#` |
| Reminders delivered | Reminder messages sent to her devices | `MSG#` |
| **Medicine adherence** | Doses taken ÷ (taken + missed) | `ADHERENCE#` |
| Falls detected / resolved by her / escalated | How each fall ended | `ALERT#` |
| **Median minutes to a family answer** | Escalation start → first accept | `ESC#` timelines |
| Messages by channel | Sent, failed, and **dry run** shown separately | `OUTREACH#` |
| Privacy rules, memories kept | Her own controls in use | `CONSENT#`, `MEMORY#` |

- **For a family:** `/impact` in the app, and `GET /suraksha/impact`.
- **For an NGO or a state health programme running many deployments:** each one writes **one de-identified row per night** (keyed HMAC of the family, region, counts only — no names, numbers, words or medicines) to **Amazon Aurora Serverless v2** via the RDS Data API. `python suraksha/scripts/impact_report.py` aggregates adherence, falls, and response times across every family.

```sql
-- analytics/warehouse.py
daily_impact (family_ref, day, region, checked_in, reminders, doses_taken, doses_missed,
              falls, falls_resolved, escalations, answer_minutes, messages_sent, messages_failed)
```

**What a programme tracks.** For a deployment across many families — through an eldercare NGO, a Resident Welfare Association or a state health programme — the primary outcomes are medicine adherence over time, minutes from a fall to a family answer, and the share of falls resolved by the parent herself (fewer false alarms reaching family). Secondary outcomes: family contacts per week (which should fall, not rise) and the parent's own sense of independence.

**Theory of change.** Fewer missed doses → better-controlled BP and diabetes. Faster, *right-person* response to falls → shorter time on the floor. Fewer false alarms and real privacy controls → parents keep wearing it, which is what makes any of it work.

---

## Tech stack

| Layer | Technology |
|---|---|
| Agents | Strands Agents · Amazon Bedrock (Nova 2 Lite) · OpenAI backup · typed Pydantic outputs |
| Policy | Cedar (`cedarpy`) · `ConsentGuard` hook · audit log |
| API | Python 3.11 · FastAPI · Pydantic v2 · httpx · Lambda Web Adapter |
| Voice | Sarvam Saaras (STT) · Sarvam Bulbul (TTS) · Amazon Polly · Amazon Transcribe |
| Data | DynamoDB single table · Aurora Serverless v2 (PostgreSQL, Data API) · S3 |
| Workflows | Step Functions · EventBridge · SQS DLQ |
| Outreach | Twilio (WhatsApp, SMS, voice/TwiML) · Amazon SNS · Amazon Connect · Web Push (VAPID) |
| Documents | Amazon Textract · Amazon Comprehend Medical |
| Web | Next.js 15 · React 19 · Tailwind CSS 4 · Framer Motion · AWS Amplify (Cognito) · PWA |
| Watch | Kotlin · Jetpack Compose for Wear OS · Health Services · foreground service |
| Infra | AWS CDK (Python) · CloudWatch · X-Ray · AWS Backup · Secrets Manager |
| Quality | pytest · moto · ruff · mypy · ESLint · TypeScript · Android lint |

---

## Repository structure

```
.
├── suraksha/                 Python API and agents (FastAPI on Lambda)
│   ├── app.py                HTTP routes
│   ├── agents/               companion, orchestrator, family Q&A, hand-off, guard call, fall + check-in scripts
│   ├── policy/               Cedar base policies, rule templates, ConsentGuard hook, autonomy tiers
│   ├── proactive/            message channel (tablet + watch copies), reminders, morning / evening check-ins
│   ├── memory/               long-term memory store, ranking, nightly summary
│   ├── documents/            Textract, Comprehend Medical, Indian timing parser, prescription flow
│   ├── notify/               outreach (Twilio, SNS, Connect), inbound replies, Web Push
│   ├── escalation/           Step Functions steps, lifecycle, single-use reply tokens
│   ├── analytics/            de-identified impact warehouse (Aurora, Data API)
│   ├── scoring/              deterministic gate + LLM judge
│   ├── voice/                STT / TTS, language handling
│   ├── store/repo.py         DynamoDB single-table repository
│   ├── lambda_worker.py      one-minute sweep · lambda_escalation.py · lambda_connect.py
│   ├── scripts/              demo_local, seed, put_secrets, reset_day, smoke_bedrock, impact_report
│   └── tests/                239 offline tests (moto DynamoDB; models, push, Step Functions faked)
├── web/                      Next.js: landing, parent tablet, family home, impact, privacy, timeline, respond, guard
├── wear-os/                  Kotlin + Compose for Wear OS: fall / wake detection, voice, reminders
├── infra/                    AWS CDK stack, Amazon Connect contact flow
├── scripts/deploy.ps1        tests → secrets → cdk deploy → seed → frontend settings
├── docs/                     architecture, screenshots
├── amplify.yml               Amplify Hosting build for web/
├── CONTRIBUTING.md · SECURITY.md · LICENSE · NOTICE
```

---

## Getting started

### Prerequisites

| For | You need |
|---|---|
| API | Python **3.11+** |
| Web | Node.js **20+** |
| Watch | Android Studio / Android SDK, JDK 17, a Wear OS 3+ watch or emulator |
| Deploy | AWS account, AWS CLI v2, AWS CDK CLI, Docker, Bedrock access to Amazon Nova 2 Lite |
| Optional | Sarvam API key (Indian-language voice), OpenAI key (backup model), Twilio account (live WhatsApp/SMS/calls) |

### Quick start (no AWS account needed)

Runs the real API against an **in-memory DynamoDB** (moto) with a seeded day for Amma: her family, medicines, a Hindi morning conversation, memories, a privacy rule, a resolved fall, an accepted escalation, a pending prescription and a week of adherence.

```bash
# terminal 1 — API on http://localhost:8002
cd suraksha
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python scripts/demo_local.py

# terminal 2 — web on http://localhost:3000
cd web
cp .env.local.example .env.local                         # NEXT_PUBLIC_SURAKSHA_API_URL=http://localhost:8002
npm install
npm run dev
```

Open **`/home`** (family), **`/parent`** (Amma's tablet), **`/impact`**, **`/parent/privacy`** and **`/command`** (timeline). Use the **"viewing as"** switcher to change between Amma and family members. Pages that read state work with no keys at all. To talk to the companion, set `OPENAI_API_KEY` or AWS credentials for Bedrock before starting the API. Outreach runs as a recorded dry run.

### Develop against AWS

```bash
cd suraksha
cp .env.example .env              # set SURAKSHA_TABLE, SARVAM_API_KEY / OPENAI_API_KEY, SURAKSHA_DEV_TOOLS=1
python scripts/seed.py            # Amma, family, medicines, labelled 13-day simulated baseline
uvicorn app:app --reload --port 8002
```

With `SURAKSHA_DEV_TOOLS=1`, requests may send `X-Dev-Member: parent | rahul | priya | …` instead of a JWT, and `POST /suraksha/dev/sweep` runs the one-minute sweep on demand. Before a rehearsal, `python scripts/reset_day.py --yes` clears today's live items, and `python scripts/smoke_bedrock.py` checks every model schema against the live provider chain.

### Watch

```bash
cd wear-os
# local.properties: suraksha.api=https://<ApiUrl>  suraksha.deviceKey=<device key>
./gradlew :app:assembleDebug
```

See [`wear-os/README.md`](wear-os/README.md) for pairing, permissions and the optional SpO₂ library.

### Run the tests

```bash
cd suraksha && python -m pytest -q          # 239 tests, offline: no network, no AWS account
```

---

## Configuration

All settings are environment variables, read in [`suraksha/config.py`](suraksha/config.py). [`suraksha/.env.example`](suraksha/.env.example) documents every one of them. Deployed functions get them from the CDK stack and one Secrets Manager bundle (`scripts/put_secrets.py`).

| Group | Key variables |
|---|---|
| AWS | `AWS_REGION`, `SURAKSHA_TABLE`, `SURAKSHA_STATE_MACHINE_ARN`, `SURAKSHA_SECRET_NAME` |
| Models | `BEDROCK_MODEL_ID`, `BEDROCK_FAILOVER_REGION`, `SURAKSHA_LLM_PROVIDER`, `SURAKSHA_FALLBACK_PROVIDER`, `SURAKSHA_OPENAI_MODEL`, `OPENAI_API_KEY` |
| Voice | `SURAKSHA_STT_PROVIDER`, `SARVAM_API_KEY`, `SARVAM_STT_MODEL`, `SARVAM_STT_MODE`, `SURAKSHA_TTS_PROVIDER`, `SURAKSHA_POLLY_VOICE` |
| Outreach | `SURAKSHA_OUTREACH_MODE` (`auto` / `live` / `dry_run`), `TWILIO_*`, `PUBLIC_API_URL`, `SURAKSHA_SMS_PROVIDER`, `SNS_SENDER_ID`, `SNS_ENTITY_ID`, `SNS_TEMPLATE_ID`, `SURAKSHA_VOICE_PROVIDER`, `CONNECT_INSTANCE_ID`, `CONNECT_CONTACT_FLOW_ID`, `CONNECT_SOURCE_PHONE`, `OPS_TOPIC_ARN` |
| Prescriptions | `DOCUMENTS_BUCKET`, `MEDICINE_MIN_CONFIDENCE` |
| Impact warehouse | `ANALYTICS_CLUSTER_ARN`, `ANALYTICS_SECRET_ARN`, `ANALYTICS_DATABASE` |
| Secrets | `SURAKSHA_VAPID_PUBLIC_KEY`, `SURAKSHA_VAPID_PRIVATE_KEY`, `SURAKSHA_DEVICE_KEY`, `SURAKSHA_HMAC_SECRET` |
| App | `SURAKSHA_PARENT_ID`, `PUBLIC_WEB_URL`, `CORS_ORIGINS`, `SURAKSHA_DEV_TOOLS` (local only) |
| Timings | `ESCALATION_CONTACT_TIMEOUT`, `INVESTIGATION_WINDOW_MIN`, `FALL_WINDOW_MIN`, `WAKE_GRACE_MIN`, `MED_FOLLOWUP_MIN`, `MED_MISSED_MIN`, `EVENING_CHECKIN_AT`, `DAY_SUMMARY_AT` |

Web: `NEXT_PUBLIC_SURAKSHA_API_URL`, `NEXT_PUBLIC_COGNITO_USER_POOL_ID`, `NEXT_PUBLIC_COGNITO_CLIENT_ID` ([`web/.env.local.example`](web/.env.local.example)). With Cognito unset, the dev identity switcher is shown.

---

## Deploy to AWS

```powershell
cd infra; python -m venv .venv; .venv\Scripts\pip install -r requirements.txt; cd ..
.\scripts\deploy.ps1 -WebOrigin https://<your-amplify-app>.amplifyapp.com -SeedPassword "<family password>"
```

The script runs the tests, writes the Secrets Manager bundle, deploys the CDK stack, seeds the family, and prints the settings for **Amplify Hosting** (`amplify.yml` builds `web/`). Subscribe to the ops topic it prints to get alarm emails.

### CDK context options

Pass with `-ExtraContext "key=value"` (or `cdk deploy -c key=value`):

| Context | Default | Purpose |
|---|---|---|
| `bedrockModelId` | `us.amazon.nova-2-lite-v1:0` | Primary model (cross-region inference profile) |
| `bedrockFailoverRegion` | `us-west-2` | Second Bedrock region for regional failures |
| `llmProvider`, `llmFallback`, `openaiModel` | `bedrock`, `openai`, `gpt-4o-mini` | Model chain |
| `sttProvider` | `sarvam` | `sarvam` or `transcribe` |
| `webOrigins` | `http://localhost:3000` | CORS origins (comma-separated) |
| `escalationContactTimeout` | `180` | Seconds each contact has to answer |
| `investigationWindowMin`, `wakeGraceMin` | `15`, `15` | Ask-her-first window; wake grace |
| `outreachMode`, `publicApiUrl` | `auto` | Live vs dry-run outreach; Twilio callback base |
| `smsProvider`, `snsSenderId`, `snsEntityId`, `snsTemplateId` | `twilio` | SMS through **Amazon SNS** with DLT ids |
| `voiceProvider`, `connectInstanceArn`, `connectSourcePhone` | `twilio` | Calls through **Amazon Connect**; deploys the contact flow and its "press 1" Lambda |
| `analytics` | off | `true` deploys the **Aurora Serverless v2** impact warehouse (0.5–2 ACU, isolated subnets, Data API) |
| `architecture` | `arm64` | Lambda architecture |
| `provisionedConcurrency`, `workerReservedConcurrency` | `0` / unset | Opt in once your account's concurrency quota allows |

### Going live with WhatsApp, SMS and calls

1. Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM`, `TWILIO_SMS_FROM`, `TWILIO_VOICE_FROM` before `put_secrets.py`.
2. Give family members real, **consenting** phone numbers (E.164) in the roster.
3. Point the Twilio number's messaging webhook at `<ApiUrl>/suraksha/twilio/inbound` and set `publicApiUrl`.
4. Until then, every send is a recorded dry run, and `/health/deep` reports each channel's mode.

---

## API reference

| Route | Who | Purpose |
|---|---|---|
| `GET /suraksha/state` | any | Shared state (family never get her transcript) |
| `POST /suraksha/parent/text`, `/parent/audio` | parent | A turn from the tablet |
| `POST /suraksha/companion/start`, `/im-okay`, `/tts` | parent | Open a conversation, "I'm okay", speech |
| `GET /suraksha/parent/reminders`; `POST …/{id}/taken`; `DELETE …/{id}` | parent | Medicines and reminders |
| `GET /suraksha/parent/memories`; `DELETE …/{id}` | parent | What Suraksha remembers |
| `GET /suraksha/parent/audit`, `/parent/consent`; confirm / revoke | parent | Privacy rules and audit |
| `GET /suraksha/proactive/pending`; `POST …/{id}/ack` | any | Messages Suraksha starts |
| `GET /suraksha/dashboard`, `/alerts/{id}`; `POST /family/ask`, `/family/note`, `/family/location` | family | Family view, questions, notes, nearest-family opt-in |
| `POST /suraksha/prescriptions`; `GET …/{id}`; `POST /suraksha/parent/prescriptions/{id}/confirm` | parent, children | Read a prescription; her yes / no |
| `GET /suraksha/impact` | any | 30-day impact numbers |
| `GET /suraksha/escalations/{id}`, `…/handoff`; `POST …/reply`, `/escalations/reply` | family | Respond to an escalation |
| `POST /suraksha/watch`, `/watch/voice`; `GET /watch/pending` | watch (device key) | Signals, voice turns, proactive messages |
| `GET /suraksha/guard/call` | guard handset (device key) | Rings while a guard is being asked |
| `POST /suraksha/twilio/voice/ack`, `/twilio/inbound`, `/twilio/status` | Twilio (signed) | Press 1, WhatsApp/SMS replies, delivery receipts |
| `GET /health`, `/health/deep` | public | Liveness; model chain, STT and outreach mode |

Full runbook: [`suraksha/README.md`](suraksha/README.md).

---

## Data model

One DynamoDB table, one item per fact, `pk = PARENT#{id}`:

| `sk` prefix | Item |
|---|---|
| `PROFILE`, `MEMBER#{id}` | Profile, home, learned routine; family roster with channels and shared distance |
| `DAY#{date}` | Wake, check-in, mood, reminders done, nightly summary |
| `TURN#…` | Conversation turns (30-day TTL) |
| `MSG#{id}` | Proactive messages per audience (tablet and watch copies), claimed once |
| `REMINDER#`, `FOLLOWUP#`, `ADHERENCE#{date}#{reminder}` | Reminders, medicine follow-ups, doses |
| `MEMORY#{id}` | Long-term memories |
| `CONSENT#{id}`, `AUDIT#…` | Her Cedar rules; every allow / deny |
| `ALERT#…`, `INVESTIGATION#`, `ESC#{id}`, `ESC_ACTIVE` | Alerts, ask-her-first windows, escalations, per-parent lock |
| `OUTREACH#…`, `OUTREACH_REF#{sid}` | Every WhatsApp / SMS / call attempt and its delivery status |
| `PRESCRIPTION#{id}` | Proposed medicines and her decision (never the page) |

`gsi1` schedules due work (`DUE_REMINDER`, `DUE_FOLLOWUP`, `DUE_INVESTIGATION`, pending messages). Details in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md#data-model-dynamodb-one-item-per-fact).

---

## Quality and testing

```bash
cd suraksha && ruff check . && ruff format --check . && mypy . && python -m pytest -q
cd web      && npm run lint && npm run typecheck && npm run build
cd wear-os  && ./gradlew :app:assembleDebug :app:lintDebug
cd infra    && cdk synth                                   # also: -c analytics=true -c voiceProvider=connect …
```

**239 tests, all offline**: DynamoDB is moto; models, push, Step Functions, Twilio, Textract and the Data API are faked at the boundary, so the logic around them is what's tested.

| Area | Tests |
|---|---|
| Fall response and calls | `test_fall.py`, `test_fall_call.py`, `test_guard_call.py`, `test_who_is_asked_first.py`, `test_location.py` |
| Escalation and hand-off | `test_escalation.py`, `test_handoff.py`, `test_twilio_webhooks.py` |
| Companion, relay and memory | `test_relay.py`, `test_memory.py`, `test_orchestrator.py`, `test_watch_voice.py`, `test_checkin_script.py`, `test_checkin_length.py` |
| Medicines and prescriptions | `test_adherence.py`, `test_prescriptions.py`, `test_proactive.py`, `test_evening_and_summary.py` |
| Privacy | `test_consent.py`, `test_pending_rule_loop.py` |
| Outreach | `test_outreach.py`, `test_aws_outreach.py` |
| Model resilience and judgement | `test_llm_fallback.py`, `test_llm_outage.py`, `test_judge_and_evidence.py` |
| Voice and language | `test_language.py`, `test_tts.py` |
| Impact | `test_impact.py`, `test_warehouse.py` |
| API and devices | `test_api.py`, `test_watch_shows_on_tablet.py` |

Static analysis: **ruff** (pycodestyle, pyflakes, isort, bugbear, pyupgrade, simplify, async, return, comprehensions), **mypy** with `check_untyped_defs`, **ESLint** (`next/core-web-vitals`, TypeScript), `tsc --noEmit`, Android lint. All configs are in the repo ([`pyproject.toml`](suraksha/pyproject.toml), [`eslint.config.mjs`](web/eslint.config.mjs)).

---

## Operations and observability

| Signal | Raised when | Goes to |
|---|---|---|
| `LLMError` / `LLMDegraded` | No model answered / a backup had to | CloudWatch alarm → SNS ops topic |
| `OutreachFailed` | A WhatsApp, SMS or call attempt failed | Alarm → SNS, plus a direct ops message |
| API 5xx | The API errors | Alarm → SNS |
| Escalation failures | A workflow step fails | Alarm → SNS; the failsafe notifies everyone and releases the lock |
| Worker DLQ depth | A sweep invocation failed | Alarm → SNS |

Structured JSON logs (`core/log.py`), X-Ray tracing on every function and the state machine, DynamoDB PITR plus **AWS Backup** daily for 35 days.

| Script | Use |
|---|---|
| `scripts/demo_local.py` | No-AWS demo with in-memory data |
| `scripts/seed.py` | Amma, family, medicines, labelled baseline (`--cognito` creates sign-ins) |
| `scripts/put_secrets.py` | Writes the Secrets Manager bundle |
| `scripts/reset_day.py --yes` | Clears today's live items before a rehearsal |
| `scripts/smoke_bedrock.py` | Every model schema against the live chain |
| `scripts/impact_report.py` | Programme-wide report from Aurora |
| `scripts/gen_vapid.py` | Web Push keys |

---

## Security

- **Identity:** Cognito JWTs verified at API Gateway; the watch and guard handset use a device key; push buttons, phone replies and Connect calls carry **short-lived, single-use HMAC tokens**.
- **Webhooks:** Twilio requests are verified with `X-Twilio-Signature`; only the Connect instance may invoke the acknowledgement Lambda.
- **Policy:** Cedar evaluation **fails closed** — unknown tools, bad input and evaluation errors are denials, and audited.
- **Secrets:** one Secrets Manager bundle; nothing secret in the repository; `SURAKSHA_DEV_TOOLS` is never set when deployed.
- **Data:** phone numbers masked in outreach records; analytics de-identified with a keyed HMAC; prescription files expire in 7 days.

Found a vulnerability? Please follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

---

## Roadmap

- [ ] **Multi-parent tenancy**: one deployment serving many families (per-parent sweeps and device keys).
- [ ] **Programme-scale deployments** with eldercare NGOs, reporting through the Aurora warehouse.
- [ ] **ABDM / ABHA** linkage and **FHIR** `MedicationRequest` import, so prescriptions can come from health records rather than photos.
- [ ] **Health-platform integrations** (for example xSpan CareHub) for appointments and care-team hand-offs.
- [ ] Approved **WhatsApp templates** in each Indian language.
- [ ] **On-watch fall model** trained on labelled data, alongside the rule-based detector.
- [ ] **Caregiver console** for NGOs: consented, aggregate-first view of many families.
- [ ] Feature-phone / **IVR** path for parents without a smartwatch.

---

## Contributing

We'd love help: new Indian languages, better fall detection, accessibility, NGO pilots, documentation. Read **[CONTRIBUTING.md](CONTRIBUTING.md)** for setup, coding standards, how to add an agent tool or a Cedar policy safely, and the PR checklist.

## Team

| | Role |
|---|---|
| **Harshendra M** | Built the initial Suraksha platform: the website and web app (landing page, parent tablet, family home, impact, privacy), the agents and API, and the AWS stack. |
| **Naomi Andrea Pereira** | Built the Wear OS watch app: fall and wake detection, voice on the wrist, and reminders and check-ins on the watch. |

## Acknowledgements

- **Code for India** and the **Code for a Billion** community, for a hackathon about problems that matter at Bharat scale.
- **UNFPA & IIPS** (*India Ageing Report 2023*) and the **LASI** study team, whose data frames the problem.
- **Sarvam AI** for Indian-language speech; **AWS** for Bedrock, Textract, Comprehend Medical, Connect and the serverless stack; the **Strands Agents** and **Cedar** open-source projects; **Twilio** for messaging and voice.
- Every parent who has ever said *"don't tell the children, they'll worry"* — this is built for you.

## License

[Apache License 2.0](LICENSE) © 2026 Harshendra M and Naomi Andrea Pereira. Free for any NGO, government body, health programme or developer to use, adapt and deploy. See [NOTICE](NOTICE).
