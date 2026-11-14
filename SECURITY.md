# Security policy

Suraksha handles information about older people's health, routines and emergencies. We take reports seriously and are grateful for them.

## Supported versions

Security fixes are made on the `main` branch. Deployments should track `main`.

## How to report

**Please do not open a public issue for a vulnerability.**

Report it privately through GitHub: open the repository's **Security** tab, choose **Report a vulnerability**, and fill in the advisory form. Only the maintainers can see it.

Please include:

- what is affected (API route, agent tool, Cedar policy, webhook, watch app, infrastructure);
- steps to reproduce, using demo data (`suraksha/scripts/demo_local.py`), never real people's data;
- the impact you believe it has: for example, family seeing something the parent's rules forbid, an escalation that can be silenced, a forged webhook, or leaked personal data.

## What to expect

- We acknowledge your report within **3 working days**.
- We aim to confirm the issue and agree a fix timeline within **10 working days**.
- We fix it on `main`, credit you in the release notes (unless you prefer otherwise), and only then discuss it publicly.

## Scope

In scope: everything in this repository — the API and agents (`suraksha/`), Cedar policies and the consent hook, outreach and webhooks, the web app, the Wear OS app and the CDK infrastructure.

High-priority classes:

- **Consent bypass**: any way for a tool call, a family question or a hand-off to reveal what a parent's Cedar rules forbid, or to reveal her conversations to anyone else.
- **Silencing safety**: any way to stop a fall escalation from reaching family, or to make the system report a send it did not make.
- **Token and webhook forgery**: replaying or forging escalation reply tokens, Twilio signatures, or Connect acknowledgements.
- **Data exposure**: personal data in logs, analytics rows, outreach records or S3 beyond the documented retention.

Out of scope: denial-of-service volume testing against deployments you don't own, social engineering, and findings in third-party services themselves (report those to the vendor).

## Safe harbour

We won't pursue or support legal action against good-faith research that follows this policy, avoids privacy violations and service disruption, and uses only demo data or accounts you own.

## Design references

How Suraksha is secured is described in the [README](README.md#security) and in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#security): Cognito JWTs, device keys, single-use HMAC reply tokens, Twilio signature verification, Connect-only invocation of the acknowledgement Lambda, a fail-closed Cedar policy, and one Secrets Manager bundle.
