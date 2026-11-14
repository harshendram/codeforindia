# Contributing to Suraksha

Thank you for helping. Suraksha is open-source (Apache-2.0) care infrastructure for India's aging parents: a voice companion, medicine reminders, fall response and family coordination, built as agentic AI under strict consent rules. Developers, designers, clinicians, translators, NGOs and families who have lived this problem are all welcome here.

This guide covers how to set up, the rules every change must keep, the coding standards, and step-by-step recipes for the changes people make most often.

## Contents

- [The promises every change must keep](#the-promises-every-change-must-keep)
- [Code of conduct](#code-of-conduct)
- [Ways to contribute](#ways-to-contribute)
- [Development setup](#development-setup)
- [Workflow: branches, commits, pull requests](#workflow-branches-commits-pull-requests)
- [Coding standards](#coding-standards)
- [Testing](#testing)
- [How-to recipes](#how-to-recipes)
- [Privacy and data rules for contributors](#privacy-and-data-rules-for-contributors)
- [Pull request checklist](#pull-request-checklist)
- [Reporting bugs and proposing features](#reporting-bugs-and-proposing-features)
- [Security issues](#security-issues)
- [License of contributions](#license-of-contributions)

---

## The promises every change must keep

Suraksha talks to an older person who may be alone and may have just fallen. These six promises matter more than any feature. A pull request that breaks one will not be merged, however good the rest of it is.

1. **Ask her first.** Family are contacted only after she has been asked and has not answered, or has said she needs help. Never earlier.
2. **Code decides safety; the model decides words.** Who is contacted, when, at what severity, and everything after a fall are decided in ordinary, tested code (`policy/tiers.py`, `agents/fall.py`, `escalation/`). A language model may phrase a sentence or suggest a tool; it never makes a safety decision on its own.
3. **Every action passes Cedar, and Cedar fails closed.** Every tool call is authorised by `policy/hook.py` before it runs. Unknown tools, bad input and evaluation errors are **denials**, and every decision is audited.
4. **Never fake an action.** If a message was not sent, nobody hears that it was. Dry runs are labelled `simulated` everywhere, including the impact numbers. Spoken confirmations come from what tools actually did (`RunEffects`), not from what the model says it did.
5. **Her conversations stay hers.** Transcripts, memories and day summaries are never shown to family. Her privacy rules are rendered from fixed templates; the model never writes policy. Safety itself cannot be switched off.
6. **No real personal data.** Not in the repository, the tests, the logs, the screenshots or the issues.

## Code of conduct

We follow the [Contributor Covenant, version 2.1](https://www.contributor-covenant.org/version/2/1/code_of_conduct/). In short: be kind, assume good intent, welcome newcomers, critique code rather than people, and remember that the people this software serves are somebody's parents. Report unacceptable behaviour privately to the maintainers through a [private security advisory](SECURITY.md#how-to-report) or a direct message to a maintainer. Reports are handled in confidence.

## Ways to contribute

| You are… | You could… |
|---|---|
| A developer | Pick an issue, add tests, harden an edge case, improve performance or accessibility |
| A speaker of an Indian language | Add or review UI strings, fixed safety scripts, timing words for prescriptions ([recipe](#add-a-language)) |
| A clinician or pharmacist | Review the prescription timing parser (`documents/medicines.py`) and reminder wording |
| An Android / Wear OS developer | Improve fall and wake detection, battery life, watch UX |
| A designer | Improve large-type, low-vision and low-literacy usability on the tablet and the watch |
| An NGO, RWA or health programme | Pilot it, and tell us what broke and what families asked for |
| Anyone | Fix documentation, report bugs, suggest features |

Good first contributions: missing tests, clearer error messages, translations, documentation fixes, and issues labelled `good first issue`.

---

## Development setup

Repository map: `suraksha/` (Python API and agents), `web/` (Next.js), `wear-os/` (Kotlin, Wear OS), `infra/` (AWS CDK), `docs/`. See the [README](README.md#repository-structure) for the full tree.

### Prerequisites

- Python **3.11+**, Node.js **20+**
- For the watch: Android Studio or the Android SDK, JDK 17
- For infra: AWS CLI v2, AWS CDK CLI, Docker
- Optional keys: `SARVAM_API_KEY` (Indian-language voice), `OPENAI_API_KEY` (backup model), AWS credentials with Bedrock access

### API (`suraksha/`)

```bash
cd suraksha
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                     # every variable is documented in this file
python -m pytest -q                                      # offline; no AWS account or network needed
```

### Run everything locally without AWS

```bash
python scripts/demo_local.py      # API on :8002 with in-memory DynamoDB (moto) and a seeded day
```

Then, in another terminal:

```bash
cd web && cp .env.local.example .env.local && npm install && npm run dev     # http://localhost:3000
```

Use the **"viewing as"** switcher to act as Amma (`/parent`) or a family member (`/home`). To talk to the companion, export `OPENAI_API_KEY` or AWS credentials before starting the demo.

### Against a real DynamoDB table

Deploy the stack (or point the AWS SDK at DynamoDB Local), set `SURAKSHA_TABLE`, then:

```bash
python scripts/seed.py
uvicorn app:app --reload --port 8002
```

With `SURAKSHA_DEV_TOOLS=1`, send `X-Dev-Member: parent | rahul | priya` instead of a JWT, and run the one-minute sweep on demand with `POST /suraksha/dev/sweep`.

### Watch (`wear-os/`)

```bash
cd wear-os
./gradlew :app:assembleDebug :app:lintDebug
```

Set `suraksha.api` and `suraksha.deviceKey` in `local.properties` (never commit it). See [`wear-os/README.md`](wear-os/README.md).

### Infra (`infra/`)

```bash
cd infra
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
cdk synth                                                                 # base stack
cdk synth -c analytics=true -c voiceProvider=connect -c connectInstanceArn=arn:aws:connect:us-east-1:111111111111:instance/example
```

---

## Workflow: branches, commits, pull requests

1. **Open or find an issue first** for anything bigger than a small fix, so we can agree on the approach before you spend time on it.
2. **Fork and branch** from `main`, named by intent: `feat/weekly-reminders`, `fix/fall-timeout`, `docs/connect-setup`, `test/inbound-yes`, `refactor/outreach-providers`, `chore/deps`.
3. **Commit** using [Conventional Commits](https://www.conventionalcommits.org/):

   ```
   feat(reminders): support weekly medicine reminders
   fix(escalation): release the lock when the failsafe runs
   docs(readme): document Amazon Connect setup
   test(outreach): cover WhatsApp → SMS fallback
   ```

   Scopes we use: `agents`, `policy`, `reminders`, `memory`, `documents`, `outreach`, `escalation`, `voice`, `analytics`, `api`, `web`, `watch`, `infra`, `docs`.
4. **Keep pull requests focused**: one concern per PR, with tests in the same PR. Rebase on `main` before asking for review.
5. **Describe the why** in the PR: what problem it solves for Amma or her family, how you tested it, and which of [the promises](#the-promises-every-change-must-keep) it touches.
6. **Review:** at least one maintainer approval. Changes to `policy/`, `agents/fall.py`, `policy/tiers.py`, `escalation/` or `notify/` need a second look, because they are safety-critical.

---

## Coding standards

### Python (`suraksha/`)

- **Python 3.11**, `from __future__ import annotations`, type hints on every public function.
- **ruff** for lint and format (line length 130; rules in [`pyproject.toml`](suraksha/pyproject.toml)), **mypy** with `check_untyped_defs`. All three must pass: `ruff check . && ruff format --check . && mypy .`
- **Settings** only through `config.py` (environment variables, documented in `.env.example`). No new `os.getenv` calls scattered through the code.
- **Time** only through `core/clock.py` (`clock.now()`, `clock.local_date()`, `clock.at_local()`), so that tests can freeze it with `clock.set_now()`. Never call `datetime.now()` directly.
- **IDs** through `core.ids.new_id()`; anything that becomes a Cedar entity id passes `safe_entity_id()`.
- **Storage** only through `store/repo.py`. Timed work goes on `gsi1` as a `DUE_*` item; once-per-day work claims a `repo.claim_dedupe(...)` key so a retried sweep never repeats it.
- **Logging** with `core.log.log(event, **fields)`, which writes structured JSON; metrics with `core.log.metric(...)`. Never log message text, transcripts, phone numbers or medicine names.
- **Model calls** go through the provider chain in `llm/`, with typed outputs in `agents/schemas.py`. Handle `LLMError` by degrading honestly.
- **Comments and docstrings explain why**, not what. Many modules open with a docstring describing the human situation they handle — keep that habit.
- **No new dependency** without a reason in the PR. Prefer the standard library and what is already in `requirements.txt`.

### TypeScript / React (`web/`)

- **ESLint** (`next/core-web-vitals`, `next/typescript`) and `tsc --noEmit` must pass, and `npm run build` must succeed.
- Call the API through `lib/api.ts`; put shared types in `lib/surakshaTypes.ts`.
- Every string the parent sees goes through `lib/i18n.ts` with **both** `hi-IN` and `en-IN`.
- Wrap signed-in pages in `AuthGate`; build layouts from `components/ui/Shell`.
- **Accessibility:** large touch targets on the tablet, real `<button>`s and labels, sufficient contrast, motion that respects `prefers-reduced-motion`.
- Keep the bundle light. The tablet may be an old, cheap device.

### Kotlin (`wear-os/`)

- Jetpack Compose for Wear OS; network calls only in `data/SurakshaHttp.kt`; long-running work in `SurakshaWatchService` / `SurakshaBrain`.
- Android lint must pass: `./gradlew :app:lintDebug`.
- Every fall-detector threshold change must say in the PR what false alarm or missed fall it addresses.

### Infrastructure (`infra/`)

- AWS CDK in Python. **Never rename existing construct IDs** (`AllyTable`, `AllyUsers`, the `AllyStack` stack id): they are live resources, and a rename would replace them, data included.
- New AWS features ship **opt-in behind a context flag** (like `analytics`, `voiceProvider`, `smsProvider`), so the base stack stays cheap and deployable on a new account.
- Least-privilege IAM, scoped to the resource. Every new function gets X-Ray tracing and, if it can fail silently, an alarm to the ops topic.
- `cdk synth` must succeed both with and without the opt-in flags.

---

## Testing

```bash
cd suraksha && python -m pytest -q
```

- **Tests are offline and deterministic.** DynamoDB is [moto](https://github.com/getmoto/moto) (see `tests/conftest.py`). Models, Web Push, Step Functions, Twilio, Textract, Comprehend Medical and the RDS Data API are **faked at the boundary**, so that the code around them is what gets tested. No test may call the network.
- **Freeze time** with `clock.set_now(...)` instead of sleeping.
- **New behaviour needs a test in the same PR.** Bug fixes start with a failing test that reproduces the bug.
- **Safety-critical paths need both directions tested**: the happy path *and* the failure path (model down, provider failing, nobody answering, Cedar denying).
- **Use Hindi test data** where the real input would be Hindi — many real bugs live in Devanagari handling.
- Before opening a PR, run the full suite plus the checks for every part you touched:

```bash
cd suraksha && ruff check . && ruff format --check . && mypy . && python -m pytest -q
cd web      && npm run lint && npm run typecheck && npm run build
cd wear-os  && ./gradlew :app:assembleDebug :app:lintDebug
cd infra    && cdk synth
```

---

## How-to recipes

### Add a tool to the companion agent

1. **Write the tool** in `agents/companion.py` with `@tool(context=True)`. The docstring is what the model reads, so say plainly when to use the tool and when not to. Record what actually happened on the run's `RunEffects`.
2. **Register its policy** in `policy/hook.py` → `TOOL_POLICIES`: the Cedar action, the topic, and the principal (the parent for her own things, the **recipient** for anything sent to someone). A tool that is not registered is denied automatically.
3. **Add Cedar permissions** if the action is new: a `permit` in `policy/base.cedar` with an `@id` and a plain-language `@desc`. The parent reads that description on her consent screen.
4. **Speak from effects**: add the confirmation template to `_compose_say` in `agents/orchestrator.py`, in Hindi and English, built from `RunEffects`.
5. **Test** the tool running, the Cedar denial path, and the spoken confirmation.
6. **Document** it in the tool tables in the README and `docs/ARCHITECTURE.md`.

### Add or change a Cedar policy

- Base policies go in `policy/base.cedar`, each with `@id` and a `@desc` written for Amma, not for engineers.
- Rules she sets herself are only ever rendered from `policy/templates.py`, which validates each one with `cedarpy`. The model fills slots; it never writes Cedar.
- `safety` must stay non-forbiddable.
- Test **both** the allow and the deny in `tests/test_consent.py`, including the emergency exception.

### Add a language

1. `voice/language.py`: add the code to `SPOKEN` (only if the TTS voice can speak it) and to `NAMES`.
2. `web/src/lib/i18n.ts`: add the strings the parent sees.
3. Fixed scripts: `agents/fall.py` and `agents/checkin.py`. These are safety-critical — have a native speaker review them.
4. `documents/medicines.py`: timing words ("morning", "after food"…) for prescriptions.
5. Policy rule wording: `TOPIC_WORDS` in `policy/templates.py`.
6. Tests: language detection, and the fall question in the new language.

### Add an outreach provider or channel

1. `notify/outreach.py`: extend `provider_for` / `ready` for the channel, and put AWS-native senders in `notify/aws_channels.py`.
2. **Build the request separately from sending it**, so dry-run mode builds exactly the same request and skips only the network call.
3. Record every attempt with `_record` (provider, mode, masked number, status). Never store a full phone number in an outreach record.
4. Any inbound webhook must **verify the provider's signature** before acting, and must be added to `PUBLIC_ROUTES` in `infra/suraksha_stack.py`.
5. Failures publish to the ops topic and emit `OutreachFailed`.
6. Test dry run, live request shape (faked transport), fallback, and signature rejection.

### Add proactive or scheduled behaviour

1. Add a step to `sweep()` in `agents/orchestrator.py`, in its own `try` so one failure can't stop the others, or schedule timed items through `gsi1` (`DUE_*`).
2. Make it **idempotent**: claim a `repo.claim_dedupe(parent_id, "<what>#<date>")` key before acting.
3. Only speak up **when there is a reason**. Quiet days should stay quiet.
4. Deliver to her through `proactive/channel.py`, which creates the tablet and watch copies and handles expiry.
5. Test it with a frozen clock, and test that a second sweep does nothing.

### Add a web page

1. `web/src/app/<route>/page.tsx`, wrapped in `AuthGate`, laid out with `AppShell`.
2. Data through `api()`; types in `lib/surakshaTypes.ts`; parent-facing strings in `lib/i18n.ts`.
3. Family pages must never request or render her conversation content.
4. `npm run lint && npm run typecheck && npm run build`.

---

## Privacy and data rules for contributors

- **Never commit real personal data**: names, phone numbers, addresses, prescriptions, recordings or transcripts. The seed (`seed/amma.json`) uses fictional people and dummy numbers; keep it that way.
- **Screenshots and logs in issues and PRs** must come from the demo data (`scripts/demo_local.py`).
- **Don't log content**: no message text, transcripts, phone numbers or medicine names in logs or metrics. Use ids and counts.
- **Analytics are numbers only.** Anything that leaves DynamoDB for the warehouse is keyed by `family_ref` (an HMAC) and holds no words, names or medicines.
- **Minimise retention**: new item types that hold anything personal need a TTL or a documented reason not to.
- **Secrets** go in `.env` (git-ignored) or Secrets Manager. Never in code, tests, `local.properties` commits, or CDK context files.

## Pull request checklist

Copy this into your PR description:

```markdown
- [ ] Linked issue / clear description of the problem this solves for the parent or family
- [ ] Keeps all six promises in CONTRIBUTING.md (ask her first, code decides safety, Cedar on every action, no faked actions, her conversations stay hers, no real personal data)
- [ ] Tests added or updated, including the failure path for safety-critical code
- [ ] `ruff check`, `ruff format --check`, `mypy`, `pytest` pass (API)
- [ ] `npm run lint`, `npm run typecheck`, `npm run build` pass (web, if touched)
- [ ] `./gradlew :app:assembleDebug :app:lintDebug` passes (watch, if touched)
- [ ] `cdk synth` passes with and without opt-in flags (infra, if touched)
- [ ] New settings documented in `.env.example` and the README configuration table
- [ ] Parent-facing strings in Hindi and English
- [ ] Docs updated (README / docs/ARCHITECTURE.md / suraksha/README.md)
```

## Reporting bugs and proposing features

**Bugs.** Open an issue with:

- what you did, what you expected, and what happened;
- the component (`api`, `web`, `watch`, `infra`) and the version or commit;
- logs or screenshots **from demo data only**;
- whether it affects a safety path (fall, escalation, outreach) — if so, put **[safety]** in the title so it is triaged first.

**Features.** Start with the person: who is it for (Amma, a child, a neighbour, a guard, an NGO), what do they need, and how would it respect her consent? Proposals that add new data flows to family members should say which Cedar topic and action they use.

## Security issues

Please **do not** open public issues for vulnerabilities. Follow [SECURITY.md](SECURITY.md).

## License of contributions

Suraksha is licensed under the [Apache License 2.0](LICENSE). By submitting a contribution you agree that it is licensed under the same terms, as described in Section 5 of the license, and that you have the right to submit it.

Thank you for helping families care without watching.
