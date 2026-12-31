# CollectiveMind AI

A real-time phone agent that solves a first mission with several human and digital sources, turns that
experience into a validated workflow, then reuses it to solve a second mission faster.

**Status: no real phone call yet.** Approval and verified execution work in simulation, against a fictional ledger
([Sprint 3](docs/sprint-3-report.md)). Implemented: signed Twilio webhooks, Conversation Relay loop (streaming,
interruptions, silence, resume after a dropped connection), event journal, daily budget guard, and a
swappable LLM provider (scripted stub or Claude). The conversation drives a durable mission engine (synthetic stock data,
sourced claims, contradictions, computed plan): the model asks through tools, deterministic code decides. A stock
manager joins the mission from another call with a six-digit code.
Reusable workflows also work in simulation only: see `python -m collectivemind.workflows.measure`.
The stock manager is identified by a registered phone (stored as a keyed fingerprint) and a code typed on the keypad.
Not implemented yet: a real test ERP.
The voice loop is tested with simulated messages only. The real model has been tried on typed sentences, before approval
existed ([results](docs/llm-trial.md)).

## Run (Python 3.12)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]" -c constraints.txt
.venv\Scripts\python -m pytest -q
copy .env.example .env    # set DATABASE_URL
.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m uvicorn collectivemind.api.app:create_app --factory --port 8000
```

`GET /health` works without credentials. `POST /voice` answers 503 until `PUBLIC_BASE_URL`,
`TWILIO_AUTH_TOKEN` and `DATABASE_URL` are set, and 403 without a valid Twilio signature.

## Safety

- `LAB_MODE=dry_run` is the default. Writes also need the target host in `WRITE_HOST_ALLOWLIST`.
- Audio is not recorded, phone numbers are not stored, words are never logged. The transcript is kept only
  during the call, to resume after a dropped connection, then erased.
- Daily limits on calls and minutes protect the budget.
- All data in `lab/` is synthetic.

Tests use SQLite; set `TEST_DATABASE_URL` to a disposable PostgreSQL database to run them there.

`python -m collectivemind.llm.trial` previews a check of the real model on seven typed scenarios. It only calls the
paid API with `--spend`, and stops before `--max-usd` (default 0.10).

Project documents (French): [decisions](docs/decisions.md), [backlog](docs/backlog.md),
[Sprint 0](docs/sprint-0-report.md) and [Sprint 1](docs/sprint-1-report.md) reports, [real-call runbook](docs/voice-spike.md).

License: [MIT](LICENSE)
