# lmloop — Technical Architecture

A small, fully-local research and coding agent. Runs any model in LM Studio (or any OpenAI-compatible server), gives it real tools, and wraps it in persistent per-project memory. Everything stays on your machine.

**Python 3.14+ stdlib** for the agent core. The REPL adds `prompt_toolkit` and `rich`. Web search uses `ddgs` (no API key), then urllib fallbacks (DuckDuckGo HTML/Lite, Instant Answer, Wikipedia). How to change the code: [DEVELOPMENT.md](../DEVELOPMENT.md).

---

## Component Map

```
lmloop/
├── bin/lmloop                  # entrypoint script
├── setup-lmloop.sh             # venv + pip install + symlink
├── requirements.txt            # prompt_toolkit, rich, ddgs
├── DEVELOPMENT.md              # contribution practices
├── docs/
│   ├── ARCHITECTURE.md         # this file
│   ├── ROADMAP.md              # active docs, next candidate, deferred work + revisit triggers
│   ├── DESIGN_MEMORY_RETRIEVAL.md  # hot paths + ranking + perf harness shipped; Layer E deferred
│   ├── FINDINGS_HERMES_AGENT.md    # research: event-driven learning (next design candidate)
│   ├── FINDINGS_OPEN_SOURCE_AGENT_HARNESSES.md  # research: harness patterns
│   ├── FINDINGS_CODE_INDEXING.md   # research: workspace code indexing (not built)
│   ├── GUIDE_MCP.md            # user guide: MCP servers, sharing, policy
│   ├── GUIDE_DOCKER_AND_OPENROUTER.md  # user guide: OpenRouter, opt-in Docker sandbox
│   └── archived/               # shipped specs and consumed research (see archived/README.md)
├── sandbox/
│   └── Dockerfile              # reference image; lmloop sandbox build records @sha256:
├── company/
│   └── openrouter_autonomous.yaml  # company allowlist; config may add ids, not remove the check
├── lmloop/
│   ├── __init__.py             # version string
│   ├── __main__.py             # raise SystemExit(entry.cli.main())
│   ├── agent.py                # gather/answer tool loop, ActTurn, skill drafting
│   ├── loop.py                 # until facade (CLI/REPL + test patches)
│   ├── graph.py                # graph facade
│   ├── entry/                  # human-facing shell
│   │   ├── cli.py              # argparse subcommands → REPL or one-shot
│   │   ├── repl.py             # interactive loop with slash commands
│   │   ├── prompt.py           # prompt_toolkit session, completers
│   │   ├── completion.py       # zsh completion from CommandMeta
│   │   └── sandbox_cli.py      # sandbox subcommand and --docker startup
│   ├── model/                  # chat, stream, display, LMS (no loop/graph)
│   │   ├── chat.py             # POST /v1/chat/completions (leaf)
│   │   ├── stream.py           # SSE ingest, overlap, repeat-halt
│   │   ├── display.py          # spinner, live printers, RoundDisplay, thinking lines
│   │   └── server.py           # LMS bring-up, models, context length, vision
│   ├── prompts/                # playbooks + steering (markdown co-located)
│   │   ├── skills/             # packaged skill prompts + skills package
│   │   │   ├── __init__.py     # name validation, system prompt
│   │   │   ├── system.md       # standing harness: curiosity, learning, growth, safety floor
│   │   │   ├── _author.md      # meta-prompt for skill drafting (not user-facing)
│   │   │   ├── _graph_mine.md  # mine phase: propose graph edges (private)
│   │   │   ├── _reconcile.md   # review contradicts edges (private)
│   │   │   ├── retro.md        # mine sessions → learnings
│   │   │   ├── investigate.md  # root-cause debugging; sibling parts under investigate/
│   │   │   ├── grill.md        # user-started interview; Index: no
│   │   │   ├── review.md       # pre-landing code review
│   │   │   ├── compact.md      # compress thread for context recovery
│   │   │   ├── qa.md           # run tests, verify changes
│   │   │   ├── learn.md        # curate and audit learnings
│   │   │   └── ceo.md          # strategy / plan review
│   │   └── steer/              # always-on rules (injected, not /name)
│   │       ├── __init__.py     # load steering markdown + live clock
│   │       ├── time.md         # relative windows; Clock is source of truth
│   │       ├── memory.md       # current question wins over context recovery
│   │       ├── skills.md       # when to follow a playbook
│   │       ├── files.md        # use file tools, stay inside workspace
│   │       └── development.md  # model-facing coding bar
│   ├── capabilities/           # tools + host I/O
│   │   ├── tools.py            # tool registry: specs + Python impls
│   │   ├── web.py              # web_search / fetch_url + HTML parsers
│   │   ├── extract.py          # PDF/Office/image/audio extraction (leaf)
│   │   ├── exec.py             # LocalBackend (default) and opt-in DockerBackend
│   │   └── files_index.py      # @path completion + ref expansion (~, abs, relative)
│   ├── memory/                 # JSONL memory; __init__.py is the memory module
│   │   ├── __init__.py         # learnings, decisions, sessions, checkpoints
│   │   ├── index.py            # derived FTS5/scan index (incremental sync)
│   │   ├── knowledge_graph.py  # opt-in JSONL knowledge graph (use_graph)
│   │   ├── context.py          # live-thread file manifest for /context
│   │   └── canvas_tui.py       # knowledge-canvas projection and full-screen keys
│   ├── run/                    # until machine + plan runner (facade is ../loop.py)
│   │   ├── until_parse.py      # --check/--keep parsing (leaf)
│   │   ├── until_runner.py     # until state machine
│   │   ├── plan_runner.py      # implementation-plan ledger, red-green gate, one review
│   │   ├── run_log.py          # until/graph JSONL run logs (leaf)
│   │   └── run_artifacts.py    # until sidecar state + artifact index (budget control)
│   ├── flow/                   # authored graphs (facade is ../graph.py)
│   │   ├── graph_dsl.py        # authored graph parse/load (leaf)
│   │   ├── graph_runner.py     # graph frontier + run_graph
│   │   ├── workflow.py         # FlowStats, lmloop flow, graph propose inputs
│   │   ├── workflow_finish.py  # terminal usage + KG hooks
│   │   └── graphs/             # packaged workflow graphs
│   │       └── company.md      # ceo → build → qa → mine
│   ├── verify/                 # checks, git snapshots, tool hooks
│   │   ├── checks.py           # derived check plans (no model calls)
│   │   ├── snapshot.py         # git temp-index refs before autonomous maker steps
│   │   └── hooks.py            # PreToolUse / PostToolUse hooks from ~/.lmloop
│   ├── mcp/                    # MCP client (stdio + streamable HTTP)
│   │   ├── config.py           # scopes, ${VAR} expansion, approvals, call policy
│   │   ├── client.py           # JSON-RPC transports + initialize / tools / roots
│   │   ├── session.py          # per-process sessions, 24h tools/list cache, catalog
│   │   ├── tooldefs.py         # mcp_find_tools / mcp_call (+ eager rows), gate, spill
│   │   └── admin.py            # `lmloop mcp` and `/mcp` verbs
│   ├── host/                   # campaign board (workers do not append here)
│   │   └── campaign.py         # multi-day plan, board, reflect ticks
│   ├── core/                   # config, commands, status, usage, continue policy
│   │   ├── config.py           # Config class, ~/.lmloop/config.json, DEFAULTS, cfg_* accessors
│   │   ├── commands.py         # CommandMeta table (CLI + slash stems)
│   │   ├── status.py           # resume / until copy
│   │   ├── usage.py            # local feature-usage JSONL
│   │   └── continue_policy.py  # intent prefixes, grounding, nudge/halt
│   ├── harness/                # evals, contracts, traces, harness reports
│   │   ├── evals.py            # usage gaps + abstention Act/Abstain/Pair
│   │   ├── contracts.py        # assertion pyramid (schema, rubric, trajectory, gates)
│   │   ├── harness_bundle.py   # harness_bundle_id fingerprint (H1, leaf)
│   │   ├── harness_report.py   # opt-in execution report from run logs (H2)
│   │   └── traces.py           # local spans, eval queue, golden inbox
│   ├── company/                # manifest (packet + envelope), allowlist, worktrees, worker, orchestrator
│   ├── spirit/                 # seed charter, actions, thoughts, traits, self.md
│   └── ui/                     # Console + markdown (no top-level ui.py — package only)
│       ├── console.py          # ANSI theming, status bars, clipboard
│       ├── markdown_view.py    # render assistant markdown (no quote gutter)
│       └── session_views.py    # rewind stack, !cmd context, /diff, /permissions
├── evals/golden/               # versioned assertion cases + baseline rates
│   ├── cases.json
│   └── baseline.json
├── tests/                      # unittest test_*.py; e2e_harness.py drives scripted-model baselines
```

---

## System Overview

Everything runs in one Python process on the user's machine. Arrows point from caller
to callee and follow the import graph in [DEVELOPMENT.md](../DEVELOPMENT.md); nothing
calls back up the stack. Leaf helpers used nearly everywhere — `core/config.py` (paths,
slug), `ui/console.py` (terminal chrome), `core/status.py` (user-facing copy), and `core/commands.py`
(command names) — are omitted so the call structure stays readable.

```mermaid
flowchart TB
  user(["User · terminal"])
  entry["cli.py · repl.py · prompt.py<br/>subcommands, REPL, slash commands, @path"]

  subgraph control["Control flow"]
    graphpy["graph.py<br/>authored workflow graphs"]
    loop["loop.py<br/>until: plan → maker → check / eval"]
  end

  subgraph core["Agent core"]
    agent["agent.py<br/>act(): gather / answer"]
    chat["chat.py<br/>POST /v1/chat/completions"]
    display["display.py<br/>live printers, spinner"]
    stream["stream.py<br/>SSE ingest, repeat-halt"]
  end

  subgraph ctx["Context and memory"]
    skills["skills.py · steer.py<br/>playbooks, system prompt, clock"]
    memory["memory.py<br/>learnings, decisions, sessions"]
    kg["knowledge_graph.py<br/>opt-in nodes / edges"]
  end

  subgraph caps["Tools"]
    tools["tools.py<br/>ToolDef registry, gates, backups"]
    helpers["web.py · extract.py · files_index.py<br/>search / fetch, file extraction, @path index"]
  end

  server["server.py<br/>LMS bring-up, context, vision"]

  lms[("Model server<br/>LM Studio or OpenAI-compatible")]
  host[("Host shell + filesystem")]
  net[("Internet")]
  state[("~/.lmloop/<br/>JSONL + markdown")]

  user --> entry
  entry --> graphpy
  entry --> loop
  entry --> agent
  graphpy --> loop
  loop --> agent
  loop -->|"--check"| tools
  agent --> skills
  agent --> chat
  agent --> display
  agent --> tools
  chat --> stream
  display --> stream
  chat --> server
  skills --> memory
  tools --> helpers
  tools --> memory
  tools --> kg
  kg --> memory

  chat -->|"HTTP"| lms
  server -->|"native API, lms CLI"| lms
  tools -->|"run_shell, file tools"| host
  helpers -->|"HTTPS"| net
  memory --> state
  kg --> state
```

Trust boundaries today:

- **Model server:** the only destination of generated-token traffic. The default is
  local LM Studio on `127.0.0.1:1234`, so nothing leaves the machine unless `base_url`
  is changed.
- **Host shell and filesystem:** `run_shell` executes on the host with the workspace as
  `cwd`. Protection is the confirm gates, `GatePolicy`, workspace scoping for file tools,
  and pre-image backups in `trash/` — there is no process isolation.
- **Internet:** only `web_search` and `fetch_url`, and their content is fenced as
  untrusted.
- **State:** human-readable files under `~/.lmloop/`, one writer per project.

One interactive turn, end to end:

```mermaid
sequenceDiagram
  actor U as User
  participant R as repl.py
  participant A as agent.act
  participant C as chat.py
  participant M as Model server
  participant T as tools.py
  participant S as ~/.lmloop

  U->>R: prompt text with optional @paths
  R->>A: messages, confirm gate, workspace
  loop gather rounds, up to max_rounds
    A->>C: messages + tool specs
    C->>M: POST /v1/chat/completions (SSE)
    M-->>C: tokens, tool_calls
    C-->>A: assistant message
    alt new tool_calls
      A->>T: run_tool_calls, concurrent reads batched
      T-->>A: results, truncated to max_tool_output
    else no tool_calls
      Note over A: this reply is the answer, gather ends
    else repeated tool set or max_rounds reached
      A->>C: one tools-off answer call
      C->>M: POST without tools
      M-->>C: final answer
    end
  end
  A->>S: session log rows
  A-->>R: thread
  R-->>U: rendered answer + memory HUD
```

---

## The Agent Loop

**Files:** `agent.py` (gather/answer, `ActTurn`), `model/display.py` (`RoundDisplay`), `core/continue_policy.py` (nudge/halt), `model/chat.py` (HTTP)

The heart of lmloop. A single function, `act()`, implements the multi-round tool loop. Every generated token comes from `chat._chat()` posting to `{base_url}/chat/completions`. Call inventory and budgets: [DESIGN_LLM_CALLING.md](archived/DESIGN_LLM_CALLING.md).

```
gather (tools on, up to max_rounds):
    msg, usage = _chat(..., tools + tool_choice=auto)
    if no tool_calls:
        return                          # natural final reply
    if this tool set was already run this turn:
        go to answer                    # exact name+args; not fuzzy text
    run tools; append results
answer (tools off, one call):
    msg, usage = _chat(..., tools omitted)
    return
```

```mermaid
flowchart TD
  start[act start] --> round[round 0 to max_rounds]
  round --> warn[warn if context over 80 percent]
  warn --> chat["_chat POST /v1/chat/completions"]
  chat --> sse{cfg.stream?}
  sse -->|yes| stream["_chat_stream SSE assemble"]
  sse -->|no| once["_chat_once JSON"]
  stream --> settle[RoundDisplay.settle]
  once --> settle
  settle --> answer{is_answer round?}
  answer -->|yes| done[return thread]
  answer -->|no| tools{named tool_calls?}
  tools -->|no| empty[after_empty_gather]
  empty -->|nudge| chat
  empty -->|stop| done
  tools -->|yes| dup{exact name plus args already run this turn?}
  dup -->|yes| force[drop tool_calls gathering=false]
  force --> round
  dup -->|no| dispatch["run_tool_calls concurrent reads"]
  dispatch --> vision{VLM plus image attachments?}
  vision -->|yes| img[append user image parts]
  vision -->|no| nextRound
  img --> nextRound{round plus 1 >= max_rounds?}
  nextRound -->|yes| force
  nextRound -->|no| round
```

Key properties:

- **No SDK dependency.** Plain `urllib` in `chat.py` against `/v1/chat/completions`. Swap `base_url` to point at Ollama, llama.cpp, OpenRouter, or anything OpenAI-compatible. Optional bearer auth via `api_key` / `OPENROUTER_API_KEY` (`config.resolve_api_key`). Transient transport failures (HTTP 408/429/5xx, socket drops, and pre-token stream errors) retry with exponential backoff up to `chat_retries` (default 2; `0` disables); permanent 4xx errors and mid-stream drops do not retry. When tools are present the payload includes `tool_choice: "auto"`; the answer round and `no_tools` omit both `tools` and `tool_choice`. User-facing remote + Docker notes: [GUIDE_DOCKER_AND_OPENROUTER.md](GUIDE_DOCKER_AND_OPENROUTER.md).
- **Tool errors are reported back** as text so the model can self-correct instead of crashing the session. Missing `read_file`/`update_file` paths suggest matching workspace filenames; `update_file` misses point to the closest line; new `write_file` paths warn when a file with the same name already exists elsewhere in the workspace.
- **Read-loop and context hygiene.** `GatherTurn` tracks consecutive read-only (`WAVE_SHARED`) rounds and resets on any edit, shell, or memory call; reaching `agent_read_budget` (default 8; `0` disables; ignored in `readonly` mode) appends one `user` control nudge (`LMLOOP_META`) instead of spamming or injecting mid-thread `system` messages. Identical `read_file` calls repeated before any mutating/shell barrier short-circuit to a short pointer. When prompt usage crosses 65% of the effective context window, older large tool results (keeping the 6 most recent verbatim) are compacted in place while preserving their first line for `/context`.
- **Usage tracking.** Prompt/completion/total tokens accumulated per-turn; fed to the UI for context fill bars.
- **Streaming is on by default** (`stream: true` in config). Completions use SSE (`stream.py`); tokens render live via `rich.Live` markdown when available (else plain tokens) in `display.py`. On a real TTY the live view is the alternate screen: SIGWINCH retargets that console and redraws, so a resize cannot leave a blank line in the main scrollback. `finish()` leaves the alt screen and reprints the full answer folded at the terminal width (list items included — never cropped). Inline Live (tests) grows with the answer and never shrinks; it only tails if it would overflow. Live refreshes on new tokens only (`auto_refresh` off) and closes when `tool_calls` start, so a long `write_file` argument stream cannot redraw the same preamble into scrollback. The chat request sends `max_tokens` (default 8192; `0` omits it) so several file-edit tool calls fit in one completion. A spinner shows until the first token, and again while tool arguments stream. Set `stream: false` for a non-SSE full reply. Within one SSE body, `stream.py` halt-loops repeating thinking (including paraphrases) and exact-repeat content. `_halted` means the round did not finish on its own: a looping answer, or looping thinking that either forced the body closed or never reached an answer — thinking that looped and then produced content before a natural `[DONE]` is a normal round. A halted stream closes before the server's `usage` chunk, so that round's `last_*` stats are zeroed (the round line omits them; context fill falls back to the estimate). A halt with no tools is unfinished: gather nudges when the model has not produced a draft (empty CoT hang, punctuation-only noise such as a run of `.` lines, or a last-line "let me…"); a halted long answer is kept. Across rounds, `act()` is gather/answer: tools stay on for up to `max_rounds` gather steps; a repeated tool set (exact name+args already run this turn) or that budget forces one tools-off answer. Eval threads use `eval_max_rounds` (default 8) instead of `max_rounds`.
- **Concurrent reads and file edits.** Consecutive tools on the same wave share a pool. The shared wave is side-effect-free: `local_read` (`read_file`, `list_dir`, `find_files`, `search_files`, `recall_memory`, `current_time`; `local_read_concurrency`, default 8), `web_search` (`web_search_concurrency`, default 2), and `web_fetch` (`fetch_url`; `web_fetch_concurrency`, default 4). A slow search does not block reads in the same wave, and web search stays capped so DuckDuckGo is not hit eight-wide. `write_file` and `update_file` are their own wave (`file_edit_concurrency`, default 6): different paths run together, a second edit of the same path waits, and the wave is still a barrier so a later read sees the write. Prompts inside that wave take one y/N lock. `run_shell`, `move_file`, `delete_file`, `remember`, `log_decision`, `reflect_thought`, and `graph_add_edge` stay serial. Results stay in `tool_call` order. Record: [DESIGN_CONCURRENCY.md](archived/DESIGN_CONCURRENCY.md).
- **`/save` is tools-off.** `act(no_tools=True)` skips `build_tools` so a checkpoint summary cannot emit tool calls.

### Who calls `act()`

```mermaid
flowchart TB
  subgraph live [Live REPL thread]
    user[user line or /skill]
    cont["/continue text"]
    user --> runTurn["_run_turn to act"]
    cont --> runTurn
  end
  subgraph iso [Fresh thread via isolated_act]
    maker["until maker"]
    evalN["until / graph eval readonly"]
    gskill["graph skill node"]
    mine["memory mine retro"]
    compact["/compact"]
    save["/save no_tools"]
    recon["/memory reconcile"]
    maker --> actIso["act"]
    evalN --> actIso
    gskill --> actIso
    mine --> actIso
    compact --> actIso
    save --> actIso
    recon --> actIso
  end
  subgraph oneshot [Bypasses act]
    draft["generate_skill_draft"]
    draft --> chatOnly["_chat tools omitted"]
  end
  actIso --> chat["_chat"]
  runTurn --> chat
  chat --> LMS["LM Studio /v1/chat/completions"]
```

Not completions: `GET /v1/models`, native `GET /api/v0/models` (context + vision), `lms` CLI, whisper, `--check` shell.

### Server management (`ensure_server`)

**File:** `model/server.py`

Before the loop starts, `ensure_server()` (`LmsClient.ensure`) checks if LM Studio is reachable. If not and `auto_start_server` is enabled, it runs `lms server start` and `lms load` (if the `lms` CLI is on PATH). Falls back to first available model if the configured model isn't loaded.

### Context limit detection

`get_context_limit()` queries LM Studio's native API (`/api/v0/models` or `/api/v1/models`) to discover the loaded model's context window. Users can override with `context_length` in config.

---

## Goal loop

**Files:** `loop.py`, `verify/checks.py`

`until` is a while-statement around isolated `act()` calls. The maker does not declare the goal done — exit codes or a **fresh** eval thread do.

```
until goal:
    plan     — flags, or checks.py derives commands (goal text, project files,
               repo docs, memory, proven history). Shown once on a TTY.
    baseline — run the plan once (until_baseline). Unrunnable inferred commands
               are dropped; unrunnable typed ones block (human gate). An inferred
               check that already passes becomes a keep. A failing keep abstains.
    maker    — isolated act() with the goal + prior handoff
    check    — run the plan. A check that went fail → pass, with keeps and
               advisory commands green, is done (no eval). Otherwise a failing
               command returns to the maker. If nothing can prove the goal,
               eval judges and every keep must still pass.
    eval     — isolated act() with read-only tools; last line STATUS: pass|fail|blocked
    fail → next maker cycle; blocked → y/N gate; pass → optional memory mine → done
```

- `checks.py` does not call the model. Trust is a property of the source: flags, goal text, project files, repo docs, user-stated memory, and proven history are authoritative. Observed or inferred memory, and CI lines whose program is not on `PATH`, are advisory — a failure sends the cycle back to the maker, a pass never finishes the run.
- `--check` and `--keep` are repeatable. Either flag disables inference for that run. `check_inference: off` disables it globally. `until_baseline: off` restores direct gating: a passing check finishes the run, with no reclassification.
- The plan is stored on the until log (`checks` on the meta row, then on the `baseline` or `plan` row). Resume reuses it and does not baseline again. A graph until-node copies the plan onto the node row's `verify` field.
- Maker and checker are different session logs. Missing `STATUS:` is `blocked`, never `pass`.
- Eval cannot `write_file`, `update_file`, `move_file`, `delete_file`, `remember`, `log_decision`, or `graph_add_edge` (`tools.READONLY_OMIT`). It may `run_shell` to verify; a destructive shell request there is simply `DENIED` under the until/graph `GatePolicy` and never re-asked.
- A failing check goes straight back to the maker — no eval turn. `DENIED:`, spawn `ERROR:`, and exit 126/127 are `blocked` → gate. A keep that already fails at baseline appends role `abstain` / `infeasible` and does not start a maker step.
- Shell commands and check-plan commands share one process backend (`exec.active_backend`). The default is `LocalBackend` on the host. `--docker` or `--docker-persist` installs a `DockerBackend` after preflight; there is no host fallback. `/stats` prints `exec: local (host)` unless that flag was passed. `bridge` publishes `127.0.0.1:3000-3010` and `127.0.0.1:8000-8010` and is not host isolation.
- `until_max_steps` (default 12) counts maker cycles **this invocation**; pause, then `/continue` or `lmloop until` with no goal resumes.
- `until_control` (`off` | `budget` | `meta`, default `off`) or `--control` on a run: injects token/cycle budget into maker and eval prompts. `budget` adds host-maintained `until/<ts>.meta/state.md` and an artifact index after failed checks; `meta` uses the same host state today (APED controller stages are planned). Maker/eval prompts always show budget usage when control is off too (L1 visibility).
- REPL `/continue` resumes `state.until_run` (the run this session started). `/new` clears that pointer and does not auto-resume a disk until-run. CLI `lmloop until` with no goal still resumes the latest open run.
- After the run stops (pass, pause, or interrupt), the REPL appends a handoff so follow-up questions have context. `lmloop until` on a TTY then enters the prompt loop (piped stdin still exits).
- Run state is append-only JSONL under `projects/<slug>/until/<ts>.jsonl`. The event is written **after** the step, so a crash retries the same role. Maker rows may include `snapshot_ref` (`HEAD` or `refs/lmloop/…`) from `snapshot.take_snapshot` when `autonomous_snapshot` is `git` and the workspace is a git repo. If an authoritative `keep` check regresses after a maker step, `snapshot.restore_snapshot` rolls the workspace back to that maker's snapshot before the next cycle. Passing `--worktree` or `--deliver branch|pr|draft-pr|merge` on `lmloop until` isolates the run under `.lmloop/worktrees/` (auto-excluded via `.git/info/exclude`), auto-commits on pass, and lands the branch/PR. Headless `until` and `graph` runs return honest exit codes (`0` pass, `2` blocked/abstain, `3` paused, `1` error). With `until_control` ≠ `off`, sidecar files live in `until/<ts>.meta/` (`state.md`, `artifacts.jsonl`).
- `agent.py` / `model/stream.py` / `model/display.py` must not import `loop`. Handlers stay in `entry/cli.py` / `entry/repl.py`.

This is control-flow, not a knowledge graph. Knowledge-graph memory is opt-in (`use_graph`) in `knowledge_graph.py`: JSONL nodes/edges, `recall_memory` hops, `/memory graph` and `/memory reconcile`. See [DESIGN_LOOP_AND_GRAPH.md](archived/DESIGN_LOOP_AND_GRAPH.md).

---

## Implementation plans

**Files:** `run/plan_runner.py`, `loop.py` (facade), `company/worktree.py` (git only)

`lmloop plan run <path>` and `/plan run <path>` execute a markdown plan one task at a time. `loop.py` re-exports the runner. The runner does not import `company` or `graph`; the CLI and REPL pass worktree callbacks from `plan_workspace_git`.

- The parser is a line scan. A task starts at `### Task`. A step is a checkbox, an optional `Run:` command, and an optional `Expected:` line. Fenced blocks are not commands. A task heading with no title is an error and the run stops.
- Each open task is one fresh `isolated_act` (using `GatePolicy.from_config`) whose prompt is that task plus the `tdd` and `verify` skills. Earlier tasks are not pasted in. `--retries N` retries a gate-failing task with its failure reason before blocking. When running in an isolated worktree, verified tasks (and any passing review fix wave) auto-commit so `plan finish --choice pr|draft-pr` always has clean commits to push.
- The ledger is `~/.lmloop/plans/<slug>/<plan-id>/progress.json`. Resume reads that file. A task marked complete is not dispatched again.
- A RED step (expected text starting with `fail`, or a title that says the step fails) cannot complete until that command exits non-zero and, later, exits 0. Any other named command needs a fresh exit 0. A `Ruling: <command> - <reason>` line waives that command and still requires some successful check. When the plan names no command, the runner uses the first command from `verify/checks.py`.
- `verify/snapshot.py` runs before the first edit of a task when snapshots are on.
- After the last task, one fresh `isolated_act` reviews with the `review` skill, the diff stat, and the plan's Review Focus. The parent sees the verdict. `BLOCKER`, `MAJOR`, `CRITICAL`, and `IMPORTANT` findings get one fix wave, which must itself show a fail-then-pass. `MINOR` and `NIT` lines are stored on the ledger and printed. There is no second reviewer.
- If the checkout is not already a linked worktree, a TTY asks once about `.lmloop/worktrees/<plan-id>` on `lmloop/<plan-id>`. The yes/no answer is `~/.lmloop/plans/<slug>/worktree.json`. Creation refuses when `.lmloop/worktrees` is not gitignored. The opened path and branch are remembered so `plan finish` merges that branch. A new in-place run clears that pointer.
- Finish offers merge, push-and-PR, or keep. Merge from inside the linked worktree lands on the main checkout. Removal uses `git worktree remove` with no `--force`, and only for a path under `.lmloop/worktrees`. Discard runs only when the user passes the word `discard`.
- The company graph in `flow/graphs/company.md` is unchanged. This is the interactive path.

See [DESIGN_SUPERPOWERS.md](archived/DESIGN_SUPERPOWERS.md).

---

## Workflow graph

**File:** `graph.py`

A graph is a list of named loops with **authored** sparse edges. Until is the inner node. There is no LLM router over a fully connected graph.

```
node <name> skill <skill> [--check cmd] [--keep cmd] [task…]
    isolated act + eval STATUS: (read-only tools) unless --check
node <name> until [--check cmd] [--keep cmd] <goal>
    existing run_until, including derived checks when no flag is set
node <name> mine                      memory mine over this graph run's session logs
node <name> … needs <pred> …          join: run only after every named predecessor passed
edge <from> -> <to> [on pass|fail|blocked]
edge <from> -> <a> <b> …              fan-out on pass only (one row per `(from, on)`)
```

- Packaged graphs live in `lmloop/flow/graphs/*.md`; `~/.lmloop/graphs/<name>.md` overrides the same name.
- One packaged graph: `company` (ceo → build → qa → mine).
- Each node is an isolated thread. Handoff is the last assistant summary, not the eval `STATUS:` line or the tool transcript.
- Missing edge for fail/blocked → HITL gate; pass with no outgoing edge is terminal success.
- `graph_max_steps` (default 24) counts **skill/until node entries this invocation** (mine and HITL gate do not count). Pause, then `/continue` or `lmloop graph` with no name resumes.
- REPL `/continue` prefers a paused `state.graph_run` over `state.until_run`. `/new` clears both pointers.
- `lmloop graph <name>` starts a run (name required). `lmloop graph` with no name resumes the latest open graph run.
- Run logs: `projects/<slug>/graphs/<name>/<ts>.jsonl`. Event written last, so a crash retries the same node.
- `loop.py` must not import `graph`. `agent.py` / `model/stream.py` / `model/display.py` must not import `graph`. Handlers stay in `entry/cli.py` / `entry/repl.py`.

---

## Tools

**File:** `capabilities/tools.py` (registry) + `capabilities/web.py` (search/fetch)

Each tool has a JSON Schema spec (for the model) and a Python callable (for execution). The `build_tools()` function returns both the OpenAI tool spec list and an impl dispatch dict.

| Tool | Purpose | Safety |
|------|---------|--------|
| `run_shell` | Execute shell commands | Destructive patterns (rm -rf, sudo, DROP TABLE…) require user y/N confirmation. `cp`/`mv`/`unzip` (extract) of a path outside the workspace also confirms. Pipe/redirection syntax is off by default (`confirm_shell_syntax`); set that key to enable. |
| `read_file` | Read file with line numbers; PDF/Office extract as text (and `@path` of those types inlines the extract); zip lists members in place; images attach as vision parts when a VLM is loaded; audio transcribes via whisper CLI | Scoped to the workspace directory captured at session start, plus paths the user attached with `@` on this turn. Relative `path` resolves there; `~` and absolute paths work. The ⚙ line and result header show the resolved path. Max 400 lines per call; when more remain the header names the exact next window (`[continue with start_line=401]`). |
| `write_file` | Create a file | Scoped to the workspace directory captured at session start. Overwriting an **existing** file asks y/N (`overwrite <path>`; rides `confirm_destructive`) and backs the old content up first. `@` attachments outside the workspace may be written only after y/N confirmation. Creates parent dirs. Result cites the resolved path (and backup). |
| `update_file` | Surgical edit: replace an exact `old_string` with `new_string` | Same scope as `write_file`. Must match exactly once unless `replace_all`; 0 or many matches return an `ERROR:` naming the line numbers. Backs up first. Result is a header plus a compact unified diff, which the REPL echoes as a dim hint. |
| `move_file` | Rename/move a single file inside the workspace | Always asks y/N (`move_file a -> b`). Destination must not exist; directories refused. Backs up first. |
| `delete_file` | Delete a single file inside the workspace | Always asks y/N (`delete_file <path>`). Directories refused (use gated `rm -r`). Backs up first. |
| `list_dir` | List directory entries | Scoped to the session workspace, plus directories the user attached with `@` this turn. Includes dotfiles. |
| `find_files` | Find files by glob (`*.py`, `src/*.ts`) or case-insensitive path substring | Git-aware via `files_index.list_project_paths` (honours `.gitignore`). Scoped to the workspace. Cap 200. |
| `search_files` | Regex search (ripgrep or grep fallback) with optional `glob`, `case_insensitive`, `context` (0–5), `fixed` | Scoped to the session workspace. Max 50 matches. Flags map 1:1 onto `rg` and `grep`. |
| `web_search` | `ddgs` metasearch (no key), then DuckDuckGo HTML/Lite, Instant Answer, Wikipedia | Optional `ddgs` dep. Content fenced as untrusted. All backends failing → ERROR (do not paraphrase-retry). |
| `fetch_url` | HTTP(S) fetch: HTML→text + links; PDF/Office extract; images attach on VLMs | Content fenced as untrusted. Returns final URL + HTTP status. TLS verified. Max 1MB download, ~10KB returned. |
| `remember` | Save a learning to project memory | Writes `~/.lmloop/projects/<slug>/learnings.jsonl`; tool result cites that path |
| `log_decision` | Record a durable decision | Writes `~/.lmloop/projects/<slug>/decisions.jsonl`; tool result cites that path |
| `recall_memory` | Keyword-search learnings + decisions | Read-only view. When `use_graph` is on, includes 1-hop graph neighbors. |
| `current_time` | UTC/local now plus 7/28/90-day lookback dates | No network. OS clock. For relative windows when Clock is stale. |
| `graph_add_edge` | Record a relationship between existing memory-graph nodes | Only registered when `use_graph` is true. Requires a `note`. |
| `task` | Run a helper `act()` on a fresh thread; only its last answer returns | Registered when `act()` passes a runner (`allow_task`, not in `tool_only` runs or inside a helper). Read-only unless `tools: "all"` and the parent turn may edit. 16 rounds. Tokens roll into the parent's stats. |
| `mcp_find_tools` | Keyword search over configured MCP servers' tools | Registered when `mcp_enabled` and a server is configured. Lists from the 24h cache, connecting only when the cache is cold. |
| `mcp_call` | Call one MCP tool (`server`, `tool`, `arguments`) | Read-only tools (annotations, else name verb) run; others go through `.lmloop/mcp.policy.json`, then the `mcp_call ` gate (irreversible tier). Refused in read-only turns. Result fenced as untrusted; past `max_tool_output` it spills to `mcp_results/`. |

Tools are registered once as `ToolDef` rows in `tools.build_tools()` (schema, validation, and impl; `int_fields` / `bool_fields` coerce the strings local models send). Slash/CLI command names and reserved skill stems come from `commands.py`. Status/resume copy lives in `status.py`.

Tool output is truncated to 12,000 chars to protect the context window.

### Confirm gates and autonomy

Every gate is one call, `confirm_gate(command: str) -> bool`. The string is either a shell command or `<prefix><detail>` (`overwrite <p>`, `update_file <p>`, `move_file a -> b`, `delete_file <p>`, `write_file <p>` for outside-workspace writes, `mcp_call <server>/<tool> <args>`). `tools.confirm_label()` owns the human label and `tools.gate_tier()` owns the recoverability tier for those prefixes; `ui.make_confirm_gate` only prints and asks.

- **Pre-image backups.** Before an existing in-workspace file is overwritten, edited, moved, or deleted, `tools.backup_file` copies it to `~/.lmloop/projects/<slug>/trash/<process-stamp>/<relative path>` (pruned after 14 days). The tool result cites the backup path; the REPL echoes it via `tools.user_notice`.
- **Interactive turns** use the y/N gate immediately; the user is present.
- **`/until` and `/graph`** wrap the same gate in `tools.GatePolicy` (`tools.autonomous_gate`, config `autonomous_gates`):
  - `files` (default): *recoverable* gates (overwrite / update / move / delete inside the workspace, all backed up) auto-approve with one dim `[auto-approved: …]` line. *Irreversible* gates (destructive shell, writes outside the workspace, copy/extract from outside) return `False` during the act — the tool returns `DENIED:` and the model is told not to work around it — and are recorded. After the maker step, `loop.boundary_approval` asks once (`ask_gate`); on yes the run appends an `approve` row (commands as JSON) and re-runs the maker with `Approved for this step: …` in the prompt, and the policy passes exactly those commands for that one step (approvals expire at the next boundary, so a later eval or node cannot reuse the yes). On no, or with no `ask_gate` (piped CLI), the run proceeds to check/eval as before. Denials from read-only evals and `--check` commands are dropped, never re-asked.
  - `none`: every gate defers to the interactive y/N as before.
  - `all`: never asks (unattended runs; explicit opt-in).
  - `confirm_shell: false` still disables all gates everywhere.

---

## Memory System

**File:** `memory/__init__.py` (JSONL CRUD) + `memory/knowledge_graph.py` (`KnowledgeGraph`)

All state is human-readable files under `~/.lmloop/projects/<slug>/`. No database, no migrations. JSONL files assume a **single writer** (one REPL or CLI process per project); concurrent appends are out of scope. ISO timestamps use `config.utc_now()`.

### State layout

```
~/.lmloop/
├── config.json                     # user settings (base_url, model, max_rounds, …)
├── usage.jsonl                     # append-only local feature-usage events (opt-out: LMLOOP_USAGE=0)
├── traces.jsonl                    # act() parent span + tool child spans (LMLOOP_TRACE=0 off)
├── eval_queue.jsonl                # parents waiting for `lmloop eval --drain`
├── evals/last_report.json          # last `lmloop eval` report (gaps + flow)
├── evals/golden_inbox.jsonl        # anonymized span failures (promote by hand)
├── history                         # REPL prompt history (prompt_toolkit)
├── skills/<name>.md                # user-authored skills (override packaged)
├── steer/<name>.md                 # user always-on steering (concatenated)
├── graphs/<name>.md                # user-authored graphs (override packaged)
├── mcp.json                        # user-scope MCP servers
├── hooks.json                      # PreToolUse / PostToolUse hooks (every project)
├── plans/<slug>/worktree.json      # remembered worktree yes/no and the open path
├── plans/<slug>/<plan-id>/progress.json  # implementation-plan ledger
└── projects/<slug>/
    ├── learnings.jsonl             # append-only; dedup at read time
    ├── decisions.jsonl             # event-sourced (decide / supersede)
    ├── sessions/<ts>.jsonl         # per-session transcript history
    ├── checkpoints/<ts>-<t>.md     # context-save handoffs
    ├── until/<ts>.jsonl            # goal-loop run log (maker / check / eval)
    ├── graphs/<name>/<ts>.jsonl    # workflow-graph run log
    ├── graph_nodes.jsonl           # knowledge-graph nodes (when use_graph)
    ├── graph_edges.jsonl           # knowledge-graph edges (when use_graph)
    ├── mcp.local.json              # local-scope MCP servers (+ disabledMcpServers)
    ├── mcp.approved.json           # approved project servers: name → entry fingerprint
    ├── hooks.json                  # hooks for this project only
    ├── cache/mcp/                  # tools/list cache per server + logs/<name>.log (stderr)
    └── mcp_results/                # MCP results longer than max_tool_output
```

**Project slug** is resolved from git remote (`owner-repo`) or directory name.

`lmloop flow` reads until and graph logs into `FlowStats` and prints eight rules (`budget-bound`, `checker-only`, `flaky-gate`, `blocked-loop`, `repeat-denial`, `dead-node`, `hot-cycle`, `bad-source`). Maker rows carry `denied` and `usage`; check rows carry `tree` when snapshots are on, which is what makes `flaky-gate` measurable. `flaky-gate` stays quiet when no row has a tree. Docker runs also store `sandbox_network` and, when set, `policy_bundle_hash` via `exec.run_log_fields`.

`lmloop eval` aggregates `usage.jsonl` and folds this project's until/graph logs into gaps. Check commands that look like secrets are dropped. An unreadable log sets `run_log_error` and a `run-log-unreadable` gap instead of omitting those signals. The text report's flow section uses the caller's config (`until_max_steps`), the same budget `lmloop flow` uses. Invalid usage rows are counted and surfaced as `invalid-usage-rows`; unknown feature names never reach the feature counter because `validate_row` rejects them first.

### Learnings (`learnings.jsonl`)

- **Append-only.** Each row: timestamp, type, key, insight, confidence, source.
- **Dedup by key, latest-wins.** At read time, only the last row per key is returned.
- **Confidence decay.** Non-user-stated entries lose 1 confidence point per 30 days. Entries with effective confidence ≤ 0 are filtered out. User-stated entries never decay.
- **Bounded injection.** Session start injects only the top-N learnings (configurable, default 8). The model pulls more on demand via `recall_memory`.

### Decisions (`decisions.jsonl`)

- **Event-sourced.** Each row is either `decide` or `supersede`.
- **Supersede retires.** A `supersede` event references the ID of the decision it replaces. `get_decisions()` computes the active set by filtering out retired IDs.
- **Bounded injection.** Top-N active decisions injected at session start (default 6).

### Sessions (`sessions/*.jsonl`)

- Full transcript of role/content pairs. Created per REPL session.
- Used by `/memory mine` to mine learnings and by `/restore` to reload a prior conversation.
- `read_session()` renders log files (including truncated tool rows) up to `max_chars`.
- `format_messages_transcript()` renders the live thread (honors `/undo`) for `/compact` and this-session `/memory mine`. Tool rows are clipped to 500 characters (live payloads can be huge); system messages and internal nudge/answer control messages are omitted.
- `/transcript` and `/copy transcript` include tool rows in full unless `max_transcript_tool_chars` is greater than 0.
- `session_messages()` rebuilds user/assistant turns for `/restore`. Tool/system rows are transcript-only (truncated, not API-shaped) and are omitted. Restore loads those turns into the in-memory thread and prints the last assistant reply — it does not start a new model turn.
- `/compact`, `/memory mine`, `/memory audit` (`/learn`), and `/save` run `act()` on a side thread so the live conversation is unchanged until the user confirms a compact replace (which starts a new session log). `/save` uses `no_tools` so the checkpoint call cannot emit tool calls. `/memory mine` exposes only `MINE_TOOLS` (`recall_memory`, `remember`, `log_decision`, optional `graph_add_edge`). A mine that does not finish tells the user; the learnings path is printed only after the miner calls `recall_memory`. Unexpected errors in a live turn stay on the REPL and append the traceback to the session log.

### Checkpoints (`checkpoints/*.md`)

- Markdown files with YAML frontmatter (title, timestamp).
- Created via `/save [title]` which asks the model to summarize the session.
- Auto-injected into context if < 14 days old.

### Knowledge graph (`graph_nodes.jsonl`, `graph_edges.jsonl`)

Opt-in (`use_graph`, default false). Owned by a `KnowledgeGraph` dataclass in `knowledge_graph.py`. When off, no graph files are created, auto-edges do not write (even if files already exist), and `recall_memory` is unchanged.

- Nodes are typed (`learning`, `decision`, `session`, `file`, `skill`, `concept`, `run`, `goal`). Latest row per `(type, key)` wins. Learning/concept nodes reuse confidence decay; others stay live. A finished until or graph run records one `run` node, a `goal` node, and hashed check-command `concept` nodes when `use_graph` is on (`record_workflow_run`).
- Edges are typed (`leads_to`, `contradicts`, `in_session`, `references`, `uses_skill`, `related_to`, `supersedes`). Endpoints that decayed away are dropped at read time.
- First use backfills nodes from existing learnings, decisions, and sessions. `remember` / `log_decision` then add `in_session` and `references` (paths mentioned in the text). `/skill` records `uses_skill`.
- `recall_memory` does keyword match plus 1-hop neighbors. `graph_add_edge` (tool, `use_graph` only) requires a `note`.
- `/memory graph` prints counts, an adjacency list, and `contradiction_clusters()`. `/memory list` / `/memory decisions` / `/memory dump` inspect learnings, decisions, and the injected snapshot. `/context` prints files in the live thread, then that same snapshot. `/memory reconcile` reviews `contradicts` clusters. `/memory mine` appends a graph-edge phase.
- CLI and REPL parse `memory`, `flow`, and `graph` through `MemoryRequest`, `FlowRequest`, and `GraphRequest`. `/history`, `/checkpoints`, and `lmloop history` share `CountRequest` (a bad count is an error); the REPL window index comes from `memory.indexed_tail`. `lmloop eval` modes come from `EvalRequest` (`--json` and `--design` are exclusive). Read-only memory verbs render in `memory.render_memory_view`. Model runs share `Console.act_display()` (`ActDisplay.for_act` / `for_isolated`); a live session uses `SessionState.act_display`. Until and graph mine callbacks share `make_session_miner`. `server.require_model` is the one bring-up failure path. `prepare_reconcile` and `skills.skill_prompt` are the shared reconcile and skill-task builders. A reconcile that does not finish prints the same line on the CLI and in the REPL. `graph propose` reviews through `offer_proposed_graph` and saves only on `y`.

---

## Context Injection

**File:** `prompts/skills/__init__.py::system_prompt()`

At session start (and each isolated `/until` or graph `act()`), the system prompt is assembled from:

1. `prompts/skills/system.md` — standing harness: curiosity, learning, growth, and the safety floor. Repo-specific practice is learned, not added as more lines here.
2. Live tool name list
3. `steer.clock_block(now=clock_now)` — UTC timestamp and calendar date, **frozen** for the REPL session or until/graph run (OS clock at start; not rebuilt every `_chat`)
4. `steer.steering_block()` — concatenated `*.md` from packaged `lmloop/prompts/steer/`, `~/.lmloop/steer/`, then `<workspace>/.lmloop/steer/` (later dirs can contradict earlier; same-name files are additive, unlike skills)
5. `steer.project_rules_block()` — `AGENTS.md` (else `CLAUDE.md`) plus `.lmloop/rules.md`, clipped at 6000 characters
6. `mcp_catalog_block()` — configured MCP servers and up to six cached tool names each. Built from the cache only; it never starts a server
7. Skill index — one `Use when:` line per public skill that is not marked `Index: no`. Bodies stay behind the `read_skill` tool, which refuses an opted-out skill; `/name` still loads it. A flat `name.md` wins over `name/SKILL.md`; a sibling file loads only when `read_skill` is called with that part. User skills override packaged ones. `/grill` (user-started interview, `GLOSSARY.md`, sparse ADRs) and the red-command gate in `investigate` adapt ideas from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT). The playbooks are rewritten in lmloop's voice.
8. Bridge-network sandbox hint, only when that backend is active.
9. `spirit.spirit_block()` — seed charter, then compressed self, traits, and open thoughts when `use_spirit` is on. Remote endpoints omit self unless `spirit_remote`.
10. `memory.context_block()` — bounded snapshot of active decisions, top learnings, and recent checkpoint (if < 14 days old), under the context-recovery heading

`/context` is the audit view of what the model is holding. It prints two sections, colored when stdout is a TTY (`Console.write_lines`):

1. **Active files** — paths in `SessionState.messages`, in first-seen order, each path on its own line (never ellipsized). A file is loaded when a successful `read_file` result, an `@` attachment excerpt, or a vision image part is still in the thread. Other `@` paths are listed as referenced but not loaded (the model has the path, not the body). `/undo`, `/new`, and a `/compact` replace drop files by dropping the messages that held them.
2. **Durable memory** — the same readable view as `/memory dump`: decisions, learnings (key, type, confidence, source, insight), graph neighbors, and the latest checkpoint with an age in words. Empty when nothing is injected.

`/memory dump` is that memory view alone. It is not the fenced `context_block` text the model receives. The file list is not written to disk and is not part of the system prompt. File-tool ⚙ lines (`format_tool_preview`) put the resolved path on its own line and do not cut it with `...`.

This keeps the system prompt small for local models with limited context windows. The clock is injected so relative windows ("last 4 weeks") do not resolve to a training-cutoff year. A long REPL session calls `current_time` when that frozen Clock is stale.

---

## REPL

**File:** `entry/repl.py` + `entry/prompt.py`

The interactive mode uses `prompt_toolkit` for:

- **As-you-type completion** for `/` slash commands (with blurbs) and `@` file paths (git-aware project index plus the current directory, plus filesystem completion for `~/`, `/`, `./`, `../`). Filesystem matches show the resolved path in the menu. A unique exact directory lists its contents (no extra `/`); `/` on a highlighted `@dir/` opens that directory instead of inserting `//`. Names with spaces complete quoted and resolve unquoted on submit. The input lexer colors `@path` and `/command` tokens (the path itself, without doubling slashes).
- **Decorative prompt** showing `cwd · model ›`.
- **Bottom toolbar** showing context fill bar, session tokens, and turn count.
- **Double Ctrl-C to exit** (first dismisses completion menu, second exits).
- **`@path` refs** on submit (`~/`, absolute, `./`, `../`, quoted or unquoted spaces, or project-relative) append a “Referenced files” block with the **resolved** path. Duplicate slashes in the typed token are collapsed. Missing tokens warn; existing ones are readable this turn **in place** even outside the workspace. PDF/Office/zip/audio attachments inline extracted text in the user message. Copy/extract of those files into the workspace, and writes to them, require confirmation.

Slash commands (`/help`, `/stats`, `/copy`, `/memory`, `/until`, `/save`, `/restore`, …) are built at runtime so newly created skills appear immediately. `/memory list`, `/memory decisions`, `/memory graph`, and `/memory dump` inspect hidden state without a model turn. `/context` adds the live thread's file list in front of the readable memory view. `/copy` writes the last assistant reply (or `/copy transcript` the session markdown) to the OS clipboard. Markdown block quotes render without Rich's `▌` gutter so `/transcript` and live replies are select-copyable. After each agent turn the REPL prints a memory HUD (`memory.MemoryHud.line()`), for example `[Mem: 3 learnings | 1 decision | graph: on | checkpoint: yes]`: active learning/decision counts, whether `use_graph` is on and populated, and whether a checkpoint newer than 336 hours exists.

Session controls (`ui/session_views.py`, bound in `repl.py`):

- **`/rewind [n]`** — `_reset_session` and `_adopt_thread` push the replaced thread (and its session log) onto a `RewindStack` (10 deep, threads with no user turn are skipped). Rewinding adopts the entry and pushes the current thread, so a second rewind swaps back.
- **`/readonly`** — plan mode. `_run_turn` passes `readonly=True` to `act()` and appends `PLAN_MODE_NOTE` to the user message.
- **`!cmd`** — runs through `tools.run_shell` without a gate (the user typed it), prints the output, and queues it in `ShellRuns`; the next turn's user message starts with it (8000 characters max).
- **`/add-dir`** — adds to `SessionState.extra_dirs`, which every turn passes as `extra_readable` and which become MCP `roots/list` entries.
- **`/permissions`** — confirm keys, `tools.gate_kind_rows()`, MCP policy, hooks, readable roots, and the last 10 declines (the REPL's gate is wrapped by `DenialLog`).
- **`/mcp`** — `mcp.admin.run_mcp_words`, then the system prompt is rebuilt while the thread has no turns. At startup `offer_mcp_approval` asks once about unapproved project servers.

Non-interactive mode (piped input or `lmloop "task"`) falls back to plain `input()` without completions.

---

## CLI

**File:** `entry/cli.py`

`argparse`-based subcommands:

| Command | Description |
|---------|-------------|
| `lmloop` | Interactive REPL |
| `lmloop "task"` | Task, then REPL prompt when stdin is a TTY (exits when piped) |
| `lmloop until [--check cmd] [--keep cmd] <goal>` | Goal loop (derived plan when no flag is given), then REPL prompt when stdin is a TTY |
| `lmloop until` | Resume latest open until-run |
| `lmloop graph <name>` | Authored workflow graph, then REPL prompt when stdin is a TTY |
| `lmloop graph propose <name>` | Draft a graph; save only on `y` (same review in `/graph propose`) |
| `lmloop graph` | Resume latest open graph-run |
| `lmloop skill <name> [task]` | Skill, then REPL prompt when stdin is a TTY |
| `lmloop skills` | List skill prompts |
| `lmloop skills new <name> [brief]` | AI-draft a skill, review, then save |
| `lmloop retro [N]` | Alias for `memory mine` |
| `lmloop memory [query]` | Peek curated learnings |
| `lmloop memory list` | Top 5 active learnings |
| `lmloop memory decisions` | Top 3 active decisions |
| `lmloop memory dump` | Readable view of injected memory |
| `lmloop memory mine [N]` | Mine last N sessions into learnings |
| `lmloop memory graph` | Knowledge-graph stats (requires `use_graph`) |
| `lmloop memory reconcile` | Review `contradicts` clusters (requires `use_graph`) |
| `lmloop decisions` | Peek durable decisions |
| `lmloop history [n]` | List session transcripts (bare paths; `n` > 0, default 15) |
| `lmloop models` | List models on server |
| `lmloop config get\|set\|show` | Manage settings |
| `lmloop completion zsh` | Print zsh completion script |
| `lmloop mcp [verb …]` | MCP servers: `list`, `get`, `add`, `add-json`, `remove`, `approve`, `enable`, `disable`, `tools`, `reconnect`, `policy` |
| `lmloop eval [--json \| --design \| --abstention]` | Usage gaps, or Act/Abstain/Pair on fixture pairs |
| `lmloop eval --gate commit\|pr\|nightly` | Assertion pyramid against `evals/golden/` |
| `lmloop eval --drain` / `--inbox` | Score the local trace queue / show flagged spans |

---

## MCP client

**Files:** `mcp/` (see the component map), wired in `capabilities/tools.build_tools()` and `prompts/skills.system_prompt()`.

- **Config.** `McpPaths.for_workspace` names every input file; `load_mcp_config` merges user, project, then local (later wins by name), expands `${VAR}` / `${VAR:-default}`, and sorts entries into usable, skipped (with a reason), unapproved (project entries whose fingerprint is not in `mcp.approved.json`), and disabled. The manager reloads when any input's mtime or size changes, and closes a live session whose entry changed.
- **Transports.** Stdio starts the command in its own process group with `LMLOOP_PROJECT_DIR` set, reads newline-delimited JSON on a reader thread (non-JSON lines are skipped as log noise), and logs stderr per server. Streamable HTTP POSTs each message, accepts a JSON or SSE reply, and carries `Mcp-Session-Id` and `MCP-Protocol-Version`; close sends `DELETE`. Server-initiated `ping` and `roots/list` are answered; anything else gets method-not-found.
- **Tools.** `tools/list` (paginated) is cached per server and entry fingerprint for 24 hours. Lazy mode exposes `mcp_find_tools` and `mcp_call`; eager mode also adds cached tools as `mcp__server__tool` rows (cap 40). Usage events: `mcp.call` (ok, ms, result digest) and `mcp.denied` (policy, no gate, user).
- **Non-goals.** OAuth sign-in (header tokens via `${VAR}` cover token servers; revisit when a server needed by users offers OAuth only), legacy SSE transport (the 2024 transport; revisit if a needed server lacks streamable HTTP), resources/prompts/sampling (no user ask yet), and background task polling.

## Hooks

**File:** `verify/hooks.py`. `HookRunner.load` reads `~/.lmloop/hooks.json` and `~/.lmloop/projects/<slug>/hooks.json` (never the repository). `build_tools` wraps only the rows a hook matches (plus `mcp_call`, which also matches as `mcp__<server>__<tool>`). A PreToolUse hook that exits non-zero, times out (10 s), or prints `{"continue": false}` turns the call into `DENIED: …` and records `hook.blocked`; PostToolUse messages append `[hook] …` to the result.

---

## Assertion gates

**Files:** `harness/contracts.py`, `harness/traces.py`, `evals/golden/`

`lmloop eval` without a gate flag still aggregates `usage.jsonl`. `--abstention` scores Act/Abstain/Pair on fixture pairs; that is separate from the trajectory abstain checker below. `--gate` runs the packaged golden cases with no model call:

- **commit** — layer 1 only (JSON Schema subset, Python `ast`, graph DSL, `validate_tool_arguments`, span shape). Any miss fails.
- **pr** — layers 1–3 (invariants, ROUGE-1 / BLEU-1 / bag-of-words cosine, rubric citation, tool order, redundant calls, rollback, abstention). A pass-rate drop greater than 2% fails.
- **nightly** — layers 1–4 (distractors and schema mutations). A miss fails the scheduled job as an alert and does not set `blocks_merge`.

`act()` appends a parent span and one child per tool call to `~/.lmloop/traces.jsonl`, and enqueues the parent. Tool arguments are omitted. `lmloop eval --drain` scores the queue later; failures are anonymized into `evals/golden_inbox.jsonl`. `LMLOOP_TRACE=0` and `LMLOOP_USAGE=0` both disable this. Full write-up: [archived/DESIGN_ASSERTION_DRIVEN_EVALS.md](archived/DESIGN_ASSERTION_DRIVEN_EVALS.md).

---

## Design Decisions (and why)

1. **OpenAI-compatible REST, no SDK.** Completions HTTP lives in `chat.py` (stdlib `urllib`). Swappable backend. `tool_choice: "auto"` when tools are present.
2. **File-only memory, computed views.** Append-only JSONL means no corruption, no migrations. You can `cat`, `grep`, or hand-edit every piece of agent memory.
3. **Bounded context injection.** Local models have small contexts — the budget is respected. Only top-N learnings and active decisions injected at start; model pulls more on demand.
4. **Self-learning is curated, not automatic.** The `remember` tool has a quality bar (enforced by `skills/retro.md`). Noisy memory is worse than none.
5. **Safety gates in code, not just prompt.** Destructive shell patterns require user confirmation regardless of what the model wants. Copy/extract of paths outside the workspace also confirms, as do overwriting, moving, and deleting existing files (each backed up first). Pipe/redirection confirms are opt-in (`confirm_shell_syntax`). Autonomous until/graph runs auto-approve only the recoverable tier and batch the rest to the cycle boundary (`autonomous_gates`). Web content is fenced as untrusted data.
6. **Skills as markdown playbooks.** Numbered steps, English conditionals, explicit report format. User skills override packaged ones with the same name.

---

## Lineage

The memory schema, context-recovery flow, skill-prompt style, careful-command gate, and injection fencing are distilled from [gstack](https://github.com/garrytan/gstack)'s patterns, reduced to what a local, single-user research loop needs.
