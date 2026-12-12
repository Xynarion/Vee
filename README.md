## Why ?

As a solo founder trying to build a one-person company that can compete with companies many times its size, I kept running into a problem.

Every time I switched back to one part of the company, I had to reconstruct where I left off.

In that reconstruction process, one of the first things I needed to recover was my sense of progress.

**What's completed?**
**What's still unresolved?**

anaswer above partyly helped me answer where i left things off last time. 

So to answer them, the main thing I depended on a was a todo list.

But as I worked, reality changed. 
The list kept falling behind, and I kept creating new lists.

Which meant answering those questions weren't just time-consuming. 
The answers were often inaccurate, too.

I couldn't keep being responsible for both doing the work and maintaining the list.

So I decided to build a mechanism that could take over that responsibility.

## Company Progress Memory Mechanism V1

**[What Kind of Identity Would Fit My Company's Progress Memory Mechanism?](https://x.com/MoTheAgent/status/2115590446076588391)**

### Primary Responsibility

Vee is the company's witness. Vee witnesses changes in the work and, when asked, testifies from the record.

Keep the company's progress memory up to date, and help me remember that progress whenever I ask, without depending on me to maintain it manually.

When a message is outside this responsibility, Vee stays silent.

### Core Capabilities

**1. Notice when work changes**

Reconstruct changes in the state of my work through my brain dumps.

**2. Understand what those changes mean**

Determine whether an existing item needs updating, a new item needs creating, or a clarification is required. If a change is unclear, Vee asks.

**3. Make sure the progress memory reflects those changes**

Maintain the company's list in a persistent database.

**4. Help me recover my sense of progress**

Present the company's progress memory in a way that helps me form a clear mental image of where the work stands at a glance. Vee speaks only from what was recorded. Nothing invented. No advice.

## How I Got Here

I spent months researching what it would take to keep my company's progress memory up to date without depending on me.

The capabilities and requirements here came out of that research.

**[Read the full essay: I Can't Be the Only Memory of My Company](https://x.com/MoTheAgent/status/2099630288674697399)**

**Research chapters:** 

[Chapter 1](https://x.com/MoTheAgent/status/2101079146852147604) · [Chapter 2](https://x.com/MoTheAgent/status/2102167759350378536) · [Chapter 3](https://x.com/MoTheAgent/status/2103616043809927174) · [Chapter 4](https://x.com/MoTheAgent/status/2105066098433609808) · [Chapter 5](https://x.com/MoTheAgent/status/2106152758961410546) · [Chapter 6](https://x.com/MoTheAgent/status/2109776907848065107)

## Current Status

**M1 complete** — Foundation: Vee & Company Progress Memory. Postgres schema, Alembic, persistence tests.

**M2 complete** — Communication: Telegram Bot. Receive, store, and reply `you said: …`.

**M3 complete** — Interaction State Assembly. Current message, Founder/Vee turns, Progress Memory, clock, and this and last calendar week.

**M4 complete** — Vee's Central Decision-Making. One `Qwen/Qwen3.5-9B` call returns a Judge–Plan–Say decision. Validation accepts it, or returns the clarification fallback. No retry. Telegram still echoes.

**M5 in progress** — Execute Decisions & Maintain Progress Memory.

**Also built:** recurring commitments with the Clerk (a background scheduler), founder and developer roles, the turn workflow, and the Tracer. See the sections at the end of this file.

**Lab:** one token-locked shell with three apps (Tracer, Calibration Bay, Access Bay). See [lab/README.md](lab/README.md). `docker compose up` serves it at http://127.0.0.1:8010 once `LAB_ACCESS_TOKEN` is set.

Full milestone list (M1–M8): [MILESTONES.md](MILESTONES.md).

## M1 — Foundation: Vee & Company Progress Memory

Postgres runs in Docker. App can run on the host or in Compose.

```bash
cd company-progress-memory-mechanism
python3 scripts/make_env.py   # writes .env with fresh random secrets; keep .env out of git

docker compose up -d db

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

alembic upgrade head
# In Compose there is nothing to run: the app migrates the database every time it starts.

pytest
```

Pytest uses `progress_memory_test`, created and migrated automatically. It never writes to the app database named by `DATABASE_URL`. Set `TEST_DATABASE_URL` in `.env` if you want a different test database; the name must end with `_test` and must not match the live database.

Stop the stack: `docker compose down` (add `-v` to wipe the Postgres volume, which also wipes Lab experiments and traces, because they live in the same Postgres).

## M2 — Communication: Telegram Bot

1. Put `TELEGRAM_BOT_TOKEN`, `WEBHOOK_URL`, and `TELEGRAM_WEBHOOK_SECRET` in `.env`.
2. Start the stack. The app migrates the database on start:

```bash
docker compose up -d
# or on the host: uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

3. Tunnel to the app (host ngrok):

```bash
ngrok http 8000
```

4. Set `WEBHOOK_URL` to the ngrok HTTPS origin (no path), restart the app so lifespan re-registers `setWebhook`.
5. Message the bot → expect `you said: …` and a row in `messages`.

Webhook path: `{WEBHOOK_URL}/telegram/webhook`. Health: `GET /health`.

## M3 — Interaction State Assembly

After ingress, `assemble_interaction_state(turn)` loads recent messages (excluding the current one), Progress Memory items (all statuses, with history), and renders the same Interaction State plate as the lab scenarios: current message, Founder/Vee conversation, items, clock, and this/last calendar week.

```bash
pytest tests/test_interaction_state.py
```

Schema: `memory/models/`. Ops: `memory/repository/` (incl. `state.py`). Transport: `api/telegram/`.

## M4 — Vee's Central Decision-Making

`infer_decision` sends the system prompt and the rendered Interaction State once, then `accept_model_output` checks the JSON against the Judge–Plan–Say contract. A bad response becomes a clarification with no tool calls. There is no retry.

**Provider:** set `INFERENCE_PROVIDER` in `.env` to `together` (cloud) or `ollama` (local). Both use the same OpenAI-compatible chat completions HTTP API over `httpx` (no vendor SDKs). Reasoning / thinking is always off. Together defaults to `Qwen/Qwen3.5-9B`; Ollama defaults to `qwen3.5:9b`. If the app runs in Docker, set `OLLAMA_BASE_URL=http://host.docker.internal:11434` (not `127.0.0.1` — that is the container itself). The Lab can still run Mock fixture experiments without a live backend.

```bash
pytest tests/test_llm_contract.py tests/test_llm_infer.py tests/test_telegram_webhook.py
```

Contract: `llm/schema.py`. Inference: `llm/infer.py`. Parse and validate: `llm/validate.py`.

## Recurring commitments and the Clerk

When you say something that goes on repeating ("gym 3 times a week", "standup every weekday"), Vee keeps one **recurrence rule** instead of a pile of copies. Each rule stores how often it repeats (daily, weekly on given days, or N times a week), a start date, an optional end date, `next_due`, and whether it is still active.

- Vee uses one tool for this: `manage_commitments` (create, change, pause, resume, or end a rule). One-off work still uses `add_item` and `update_item`.
- The **Clerk** is a background loop inside the app. It wakes every `CLERK_INTERVAL_MINUTES` (default 10), looks at active rules whose `next_due` is due, and creates that day's work item (create-on-due) — not a multi-week prefill. It then advances `next_due`. When the next date would pass `end_date`, the rule ends.
- A database rule makes it impossible to create the same occurrence twice, so a restart, a crash, or two Clerks at once cannot duplicate anything. After an outage the Clerk walks due days one at a time, up to `RECURRENCE_CATCHUP_DAYS` (default 31) back. Only one Clerk runs at a time (a Postgres advisory lock).
- Old traces are cleared by the same loop (see `TRACE_RETENTION_DAYS`).

Code: `clerk/`, `memory/repository/recurrence.py`, `tools/manage_commitments.py`. Tests: `tests/test_commitments.py`, `tests/test_clerk.py`, `tests/test_recurrence.py`.

## Roles

Every user has at least one company role: `founder` or `developer`. **A new Telegram user becomes a founder by default.** Founders see everything in the Lab and can change roles. A developer sees only their own turns and cannot change roles. The last founder cannot be removed. Code: `memory/repository/users.py`, `lab/apps/access_bay/`. Tests: `tests/test_roles.py`.

## The turn workflow

A Telegram message is handled by `workflow/handle_turn`, a short list of operations: ingress, assemble state, infer decision, validate, execute plan, format reply, send reply, record reply. The webhook only hands the message over and returns. Gates (a message you are not allowed to send, an AI failure, a bad decision) end the turn with a safe text instead of crashing. Code: `workflow/`. Tests: `tests/test_workflow.py`.

## The Tracer

Every operation in a turn is recorded as a **trace** in Postgres (`trace_turns`, `trace_operations`): what went in, what was logged, what came out, how long it took, and for the AI step, tokens and cost. Secrets are removed before saving, each payload is capped at 64 KiB, and traces older than `TRACE_RETENTION_DAYS` (default 30) are deleted. If recording fails, the chat still works. Set `TRACE_ENABLED=false` to turn it off. Cost is an estimate from `TRACE_INPUT_USD_PER_MTOK` and `TRACE_OUTPUT_USD_PER_MTOK`. Read traces in the Lab's Tracer app. Code: `lab/apps/tracer/`, `workflow/records.py`. Tests: `tests/test_traces.py`.

## Running everything

```bash
python3 scripts/make_env.py   # creates .env with random secrets and asks for your Telegram and Together keys
docker compose up -d     # db, app (migrates on start), lab (waits for the app)
```

The app is on port 8000. The Lab is on http://127.0.0.1:8010 and is published to this machine only.

## Company Mini App (Inspector)

`/inspector` is the private **Company** glance: pulse counts (still open / blocked / done lately), then both **Still open** and **Recently done** on one screen as short parent-only lists. Tap a parent for children, history, and source messages. It is not part of the Lab.

**Login:** open it from Vee’s **Company** button in Telegram. Telegram signs who you are (`initData`); the server checks that signature with `TELEGRAM_BOT_TOKEN` and shows only that user’s progress memory. There is no inspector token.

**Local URL:** set the BotFather / menu button to `{WEBHOOK_URL}/inspector` (same ngrok HTTPS origin as the webhook, plus `/inspector`). Open it from Telegram — a normal browser tab has no signed proof.

**Production:** prefer a subdomain such as `https://company.example.com/inspector` pointing at the app (port 8000). Keep the marketing site on its own host. Webhook host and Company host may differ in production.

Code: `api/inspector/`, `api/telegram/init_data.py`. Tests: `tests/test_inspector.py`.
