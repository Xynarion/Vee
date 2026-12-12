# Vee Lab

One locked control room for Vee, served on port 8010. It has three apps behind one key deck, plus Access Bay off the deck:

| Key | App | What it is for |
|---|---|---|
| 1 | **Tracer** | See what Vee did with each real message, operation by operation. |
| 2 | **Calibration Bay** | Run the Together decision benchmark and read the scores. |
| 3 | **Memory** | Searchable Progress Memory for the acting user (id, status, title, parent, dates). |
| — | **Access Bay** | Token, who is acting, and who holds which role. Open from the actor strip or **A**. |

Python + FastAPI + Postgres (the same database as Vee) + plain HTML, CSS, and JavaScript. No Node, no build step.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # set LAB_ACCESS_TOKEN, DATABASE_URL; TOGETHER_API_KEY or INFERENCE_PROVIDER=ollama for live runs
alembic upgrade head
```

`LAB_ACCESS_TOKEN` is required. If it is empty the Lab refuses everything except `/health` and answers 503 so it is never left open by accident. Make it long and random:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Launch

```bash
docker compose up -d
# or on the host: python -m lab        (do not use --reload: open SSE streams deadlock the reloader)
```

Open http://127.0.0.1:8010. Compose publishes the Lab on this machine only (`LAB_BIND`). Put your own TLS and network protection in front before exposing it anywhere else.

## Using the shell

1. **Airlock.** Enter the token. Wrong tries slow down after the third.
2. **Status strip** (top, ~40px): the Vee mark, a lock lamp (tooltip only), and the acting user's name with role chips. Click the actor to open Access Bay. The strip does not name the screen.
3. **Screen** (middle): the display for the selected app. Headers carry only what that screen needs (Tracer: title + Refresh; Calibration Bay: its run strip; Memory: title + Refresh; Access Bay: title).
4. **Key deck** (bottom): the three deck apps in the middle (Tracer, Calibration Bay, Memory), plus **Logout** apart at the right in amber. A glowing bar slides under the active deck key only (hidden while Access Bay is open).

| Keys | Does |
|---|---|
| Left / Right | Move between the three deck apps, round and round. The screen follows. Arrows never reach Logout or Access Bay. |
| 1 / 2 / 3 | Jump straight to a deck app (also works from Access Bay). |
| A | Open Access Bay (one press; not double-armed like Logout). |
| L, then L again | Log out. The first press arms it (the Logout key pulses and says "Press L again"). The second press does it. Any other key, or four seconds, cancels it. Holding L down does not count as a second press. |
| Esc | Leave a text field; close a modal (Memory detail / X-Ray) first if open; from Access Bay, return to the last deck app. |

Arrow keys, digits and L belong to text boxes while you are typing in one. Motion (power-on, flicker) is switched off when your system asks for reduced motion.

On a phone or iPad (about 900px and 560px wide), the console padding tightens, the key deck stays tappable (≥44px), hints hide on the narrowest width, the Airlock stacks the token field and Enter, and the X-Ray pop-up goes nearly full-bleed. Wide Calibration Bay tables scroll inside their panel instead of the page.

## How the Lab is locked

- The **token** is the lock. Every API call carries `Authorization: Bearer <token>`. Lab API responses send `Cache-Control: no-store` so rosters and names are not kept by a browser or proxy cache.
- The **acting user** (`X-Lab-User-Id`) only decides what you see. It is not a second password: anyone holding the token can pick any user, so treat the token as the trust boundary. `GET /api/actors` therefore needs only the token, so you can pick who you are.
- A **founder** sees every turn and the whole crew and can edit roles. A **developer** sees only their own turns, sees only themselves in the crew list, and gets 403 on role edits. The last founder cannot be removed (409).
- **Anyone who messages the bot and holds the Lab token can read every user's messages** (as a founder). New Telegram users still start as founders; change that in Access Bay when you need to.
- The acting user's live Telegram name is read on login via `/api/whoami` and kept only in this tab (`sessionStorage` key `vee-lab-names`). It is cleared on logout. Names are never written to the database.

## Calibration Bay

One Together call per run. Two fixture packs share the dropdown:

- **Brain-dump** scenarios 01–08 (new work, missing event time, time resolved, duplicate login, four updates, conflicting family-meeting time, silence on a greeting, and the recurring "gym 3 times a week" commitment).
- **Remembering** scenarios 01–02 (day alignment and last-week reflection on Saturday 14 November 2026). Each has its own Progress Memory plate and traps such as cancelled gym, uncompleted standup, prior-week doctor, and this-week items.

Planned `add_item`, `update_item`, `manage_commitments`, and `search_items` calls are **scored as data and never executed**. A run is **PASS** only if every check is pass/variant. Schema-valid runs at **90%+** that miss a check are **CLOSE**, not FAIL.

- **Mock inference** (Lab UI toggle / golden fixtures) is the default when provider is `together` and `TOGETHER_API_KEY` is empty.
- Live runs use `INFERENCE_PROVIDER` (`together` or `ollama`) over httpx, `temperature=0`, reasoning/thinking off, JSON response format, streaming.
- Pricing fields are editable assumptions ($0.17 / $0.25 per million tokens), not invoices.
- Leaving the app and coming back reconnects to the current experiment; it does not start a new Together job. **Run Again** force-starts a new one. **Stop** prevents further runs.
- Experiments, and the individual prompt tests inside them, live in Postgres (`prompt_calibration_experiments`, `prompt_calibration_tests`). Export JSON or CSV from the app; both include the Interaction State input context, and CSV includes each check's `expected` and `actual`.

### Contract notes (not silent prompt edits)

The model is sent `llm/prompt.py` unchanged.

- The prompt's output object is `judge` / `plan` / `say`. That is `llm.schema.Decision`; the Lab validates the same contract.
- The prompt's example JSON is instructional notation, not literal JSON Schema, and has a stray `}` inside `plan.tool_calls`. The Lab validates the intended object, not that typo.
- If `say.types` includes `testimony`, `say.testimony` is required. A null payload is a schema failure, not a pass.
- `say.testimony.aim`, `view_reason`, and `scope_reason` are required, and so is `purpose_reason`. The scope reason should name the current date and why those start/end dates were chosen.
- Remembering scores temporal reasoning in three independent places: `judge.understanding.requested_period`, `say.testimony.scope`, and `item_ids`.
- `json_object` is the default Together response format. `json_schema` is an optional experiment setting and may not be supported by Qwen3.5-9B.

## Tracer

1. **Memory Portal.** One searchable floating combobox of messages, newest first. Each row shows the channel (`telegram`, …) and status. The list pages on the server (`offset` / `total`, 30 per page by default) and floats in a page-level layer so no panel clips it. **Refresh** stays as a small header button.
2. **Vital Signs.** Status, total time, tokens in and out, inference cost, and the number of operations. Anything that was not measured shows `—`, never a made-up zero.
3. **Neural Spine.** Every operation as its own element, named exactly as traced (`infer_decision`, …), in the order it ran. Front icons mark intelligence (spark) vs mechanics (cog) and success vs failed; then the name with latency beside it, and for intelligence `in · out · $`. Connectors between rows carry the arrow name, path colour (cyan / red recovery / amber silence), dashed `skipped: …` bypasses, and terminal nodes when the turn stayed silent or the reply was not delivered. Motion respects reduced-motion.
4. **X-Ray Chamber.** Click an operation. The pop-up shows only **Input**, **Logs**, and **Output**, in that order. Assemble and infer both record the rendered prompt (system + Interaction State) as input (shown as message blocks). Every other structured Input/Output is pretty-printed indented JSON for inspection, with embedded JSON strings (such as Decision text inside `raw_text`) expanded. An error is the last log line. Empty sections say "Nothing recorded".

Traces are saved by the app, not the Lab, so the Tracer shows real Telegram messages as they happen.

## Memory

Acting user's Progress Memory only (pick another actor in Access Bay to inspect theirs). Tabs switch between **Items** and **Commitments** (recurrence rules). Search by id or title; list pages at 25 (max 50).

- **Items:** full `itm_…` id, status, truncated title, `parent_id` as a link, updated time, plus a **hist** peek. Row click opens a modal with fields, parent/children drill-down, and history.
- **Commitments:** full `rec_…` id, status, title, pattern summary, `next_due`. Row click opens a field modal.

No editing in v1.

## Access Bay

Off the deck: open from the actor strip or **A**. Esc returns to the last deck app. Shows the masked token, a searchable floating actor picker, and a paged crew list (search, All/Founders/Developers chips with counts, 25 rows, Show more). List rows carry a masked platform id (`telegram ···4821`); expanding a row (founder only for others) loads the full id. Role edits are staged, reviewed, and applied all-or-nothing with `expected_roles` (409 if stale). An audit table `role_changes` (migration `20261207_0005`) stores ids and roles only; founders can read it under Recent changes.

## Code layout

The Lab uses the same split as `memory/`:

```
lab/
  app.py, auth.py, runner.py   server, login, and experiment runs
  domain/       pure logic, no database: scenario, contract, evaluate, periods,
                scoring/, fixtures/, tracer_cost, tracer_safety
  models/       database tables: calibration.py, tracer.py
  repository/  database reads and writes: calibration.py, tracer_reads.py, tracer_writes.py
  apps/         app backends: tracer/api.py, access_bay/api.py, memory/api.py
  static/       the front end (see below)
```

Calibration Bay's routes are still in `app.py`. They can move to `apps/calibration_bay/` in a later step.

## Static files

All of the front end lives in one folder, `lab/static/`:

```
lab/static/
  index.html          the only page
  lab.css             tokens, shared components, shell, then each app under a banner
  lab.js              LabTheme, LabShell, then each app (each registers, then LabShell.start())
  fonts/              JetBrains Mono + IBM Plex Sans (WOFF2) and their OFL licence files
```

Apps register with `LabShell.register({ id, mount(root), unmount() })`. Deck keys come from `DECK_APPS` (Tracer, Calibration Bay, Memory); Access Bay is registered but opened off-deck. Draw with the theme's components and tokens; keep app CSS to layout that only that app needs.

## Theme (Night Bridge)

One look every display shares: a sci-fi command center that stays easy to read for long hours.

| Piece | Holds |
|---|---|
| `lab.css` `:root` | Every colour, glass tokens, type scale. JetBrains Mono for data; IBM Plex Sans for sentences. |
| `LabTheme` in `lab.js` | `readColor`, `buildChip`, `buildIcon`, `pickScoreTone`, `replayClass`, `isMotionReduced`. |

How it stays readable while looking like a command center:

- **The style is in the frame.** Plates, a faint grid, lit lamps, glass on controls. Glow lives on edges and lamps, not on body text.
- **Glass controls.** Buttons, tabs, inputs, the Airlock, the picker and its list use `--glass-*` tokens (blur ≤12px, fill ≥60% opaque), with solid fallbacks when `backdrop-filter` is missing, transparency is reduced, or forced colours are on.
- **Contrast is measured.** Every text colour is at least 7:1 on every surface; text-vs-panel stays around 13:1 or softer. Input borders at least 3:1.
- **Colour means something.** Cyan = mechanics and chrome, violet = intelligence only, green = ok, amber = warning / silence, red = failure, blue = chart ink.

Rules (enforced by `tests/test_lab_theme.py`):

- No hex / `rgb()` outside the one `:root` block (black shadows excepted). No external font or CDN URLs.
- Scripts do not hard-code colours. Ask `LabTheme.readColor("cyan")`.
- Do not restyle `.chip` or `.role-chip` in an app; use `LabTheme.buildChip`.

## Tests

```bash
pytest tests/test_lab_contract.py tests/test_lab_evaluate.py tests/test_lab_api.py tests/test_lab_remembering.py \
       tests/test_lab_auth.py tests/test_lab_memory.py tests/test_calibration_store.py tests/test_traces.py \
       tests/test_roles.py tests/test_lab_theme.py
```

These need Postgres. Pytest uses `progress_memory_test`, created automatically, and never writes to the app database named by `DATABASE_URL`.

Browser checks (`tests/test_browser_escaping.py`) start the real Lab and Inspector and drive Chromium to confirm hostile text stays text. They need the dev requirements and a Chromium build:

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium
pytest tests/test_browser_escaping.py
```

Without Playwright or Chromium, this file is skipped.
