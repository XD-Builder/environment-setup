# lmloop — a local agent loop for LM Studio

A small, fully-local research and coding agent. It runs any model you have in
LM Studio (or any OpenAI-compatible server), gives it real tools (shell, files,
code search, web search, web fetch), and wraps it in persistent per-project memory so it
gets smarter about your projects over time. Everything — model, loop, memory —
stays on your machine.

The agent loop is Python 3.14+ **stdlib** for HTTP and tools. The interactive REPL
requires [`prompt_toolkit`](https://github.com/prompt-toolkit/python-prompt-toolkit)
and [`rich`](https://github.com/Textualize/rich). Web search uses
[`ddgs`](https://github.com/deedy5/ddgs) (no API key), then urllib fallbacks.
Setup installs these into `lmloop/.venv`. State is human-readable JSONL/markdown
under `~/.lmloop/`.

## Setup

```bash
./setup.sh agent          # from the environment-setup repo root
# or directly:
bash lmloop/setup-lmloop.sh
```

Setup requires **Python 3.14+** (see `lmloop/.python-version`). It creates
`lmloop/.venv`, installs `requirements.txt` (prompt_toolkit, rich, ddgs), and
symlinks `lmloop` into `~/.local/bin`.

Run tests:

```bash
cd lmloop && PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v
```

GitHub Actions (`.github/workflows/ci.yaml`) runs that suite, scripted-model
baselines per component, holistic flows (until, memory, graph, remote-shaped auth,
`@path`), and the same agent suite inside the reference sandbox image (host
`LocalBackend` in-container; not `lmloop --docker`). Nothing in CI calls LM Studio
or OpenRouter.

Contribution practices (module layout, exceptions, where to patch tests) are in [DEVELOPMENT.md](DEVELOPMENT.md).

LM Studio's `lms` CLI is optional but recommended: with it installed, lmloop
auto-starts the server (`lms server start`) and auto-loads a model (`lms load`)
when nothing is running.

Zsh tab completion is wired via `shell/.zshrc` (`load_completion lmloop lmloop completion zsh`).
After installing the binary, open a new shell (or re-source `~/.zshrc`).

## Usage

```bash
lmloop                                  # interactive REPL
lmloop "why does setup.sh fail on linux?"   # one-shot task
lmloop until make the tests pass          # derive a check plan from the project
lmloop until --check 'pytest -q' make tests pass
lmloop until --keep 'npm run lint' tidy the parser
lmloop until --worktree --deliver draft-pr --check 'pytest -q' fix issue 42
lmloop until --control budget --check 'pytest -q' fix the failing test
lmloop until                            # resume latest open until-run
lmloop plan run docs/plans/2026-11-06-widget.md --retries 2
lmloop plan status
lmloop plan finish --choice merge       # or pr, keep; discard only on the word discard
lmloop graph company
lmloop graph                            # resume latest open graph-run
lmloop retro                            # alias for memory mine
lmloop memory graph                     # knowledge-graph stats (use_graph)
lmloop memory index                     # FTS5 / scan index status
lmloop memory reindex                   # rebuild index.sqlite3 from JSONL
lmloop memory canvas [query]            # knowledge canvas (full-screen TTY, else text)
lmloop memory reconcile                 # review contradicts clusters (use_graph)
lmloop flow [--json]                   # until/graph stats and suggestion rules
lmloop graph propose <name>             # draft a workflow graph from flow stats (≥5 finished runs)
lmloop skills                           # list skill prompts
lmloop skills new deploy "roll out staging safely"   # AI draft → review → save
lmloop skill investigate "vim plug install hangs"
lmloop skill review                     # review the current branch diff
lmloop models                           # models loaded on the server
lmloop config show|get|set              # settings (~/.lmloop/config.json)
lmloop eval [--json | --design | --abstention | --gate commit|pr|nightly | --drain | --inbox]
lmloop --docker until make the tests pass   # opt-in ephemeral sandbox (host is the default)
lmloop sandbox status                   # local (host) unless this process passed --docker
lmloop --docker company run --goal "…"  # opt-in company: remote allowlist, worktrees, gates
lmloop campaign start --goal "…"        # multi-day plan store (host); resume runs the daily tick
lmloop spirit log                       # actions, thoughts, traits for this repo
lmloop completion zsh                   # print zsh completion script
lmloop mcp add docs https://mcp.example.com/mcp    # add an MCP server (local scope)
lmloop mcp add files -- npx -y @modelcontextprotocol/server-filesystem .
lmloop mcp                              # servers, scope, and state
```

### MCP servers, hooks, subagents, and project rules

**MCP.** lmloop is an MCP client (stdio and streamable HTTP). Servers come from
three scopes; a name in a higher scope wins:

| Scope | File | Notes |
|---|---|---|
| `local` (default for `mcp add`) | `~/.lmloop/projects/<slug>/mcp.local.json` | yours, this project only |
| `project` | `<repo>/.mcp.json` | shared in the repo; each server needs your approval once (the REPL asks at startup; `lmloop mcp approve`) and again whenever its entry changes |
| `user` | `~/.lmloop/mcp.json` | yours, every project |

Files use the common `{"mcpServers": {"name": {...}}}` shape. A stdio entry has
`command`, `args`, `env`; an HTTP entry has `"type": "http"`, `url`, `headers`.
`${VAR}` and `${VAR:-default}` expand from the environment, so keep tokens out
of the file (`-H 'Authorization: Bearer ${GITHUB_TOKEN}'`); a server with a
missing variable is skipped and `lmloop mcp` says why.

The model sees two tools: `mcp_find_tools` (keyword search across servers) and
`mcp_call` (server, tool, arguments). The tool list is cached for 24 hours, so
the system prompt names servers and sample tools without starting them; a
server starts on first use. `lmloop config set mcp_tool_mode eager` also adds
each cached tool as its own `mcp__server__tool` row (up to 40).

Tools marked read-only (MCP annotations, else a `get_`/`list_`/`search_`-style
name) run without asking. Anything else asks y/N, unless
`<repo>/.lmloop/mcp.policy.json` allows or denies it:

```json
{"default": "ask",
 "rules": [{"server": "github", "tools": ["create_issue"], "action": "allow"},
           {"server": "*", "tools": ["delete_*"], "action": "deny"}]}
```

`lmloop mcp` verbs (also `/mcp` in the REPL): `list`, `get <name>` (secrets
redacted), `add [-s scope] [-e K=V] [-H 'K: V'] <name> <url | -- command args…>`,
`add-json <name> '<json>'`, `remove`, `approve [names… | --all]`,
`enable` / `disable`, `tools [name] [--refresh]`, `reconnect`, `policy`.
Walkthrough: [docs/GUIDE_MCP.md](docs/GUIDE_MCP.md).

**Hooks.** `~/.lmloop/hooks.json` (every project) and
`~/.lmloop/projects/<slug>/hooks.json` run a command before or after matching
tools. The repo cannot add hooks: a clone must not be able to make lmloop run
its commands.

```json
{"PreToolUse":  [{"matcher": "run_shell", "command": "~/bin/check-shell.py"}],
 "PostToolUse": [{"matcher": "mcp__github__*", "command": "notify-send 'github call done'"}]}
```

The hook gets `{"event", "tool", "args", "cwd", "project_dir"}` (plus `result`
after) as JSON on stdin. A PreToolUse hook blocks the call by exiting non-zero
or printing `{"continue": false, "message": "why"}`; a PostToolUse message is
appended to the result. Hooks time out after 10 seconds. `/permissions` lists them.

**Subagents.** The `task` tool runs a helper on a fresh thread for broad
searches or side investigations; only its final answer comes back, so the main
context stays small. Helpers are read-only unless the model asks for
`"tools": "all"` and the turn itself may edit. Helper tool lines print with `↳`.

**Project rules.** `AGENTS.md` (or, when absent, `CLAUDE.md`) at the workspace
root, plus your untracked `.lmloop/rules.md`, are added to the system prompt
(first 6000 characters) under "Project rules".

### Implementation plans

`lmloop plan` runs a markdown plan under `docs/plans/`. It is separate from
`lmloop campaign` and from `lmloop skill plan` (that skill writes the campaign
JSON). In the REPL the same runner is `/plan`.

```bash
lmloop plan run docs/plans/2026-11-06-widget.md --no-worktree
lmloop plan finish --choice merge|pr|keep
lmloop plan finish --discard discard
```

Before the first run in a repo, a TTY asks once whether to isolate the work in
`.lmloop/worktrees/<plan-id>` on branch `lmloop/<plan-id>`. The answer is
remembered in `~/.lmloop/plans/<slug>/worktree.json` (no new config key).
`--worktree` and `--no-worktree` override it. The directory is created only
when `.lmloop/` is gitignored. A red baseline is printed; continue with `y`
on a TTY or `--allow-red-baseline` otherwise.

Progress lives in `~/.lmloop/plans/<slug>/<plan-id>/progress.json`. A later
`plan run` of the same file skips tasks the ledger marks complete. A task
with a failing step stays open until that command is seen failing and, later,
exiting 0. A completion claim with no fresh exit 0 stays open. After the last
task, one fresh review runs. Blocking findings get one fix wave. Minors are
listed and left for later.

`plan finish` asks for one of three outcomes: merge into the fork base
locally, push and open a pull request (`gh` when it is installed, otherwise
the push command), or keep the branch. A worktree lmloop opened is removed
after a local merge. `plan finish --discard discard` is the only way to drop
that worktree and branch. Any other discard word is refused.

The playbooks the runner expects are `design`, `write-plan`, `tdd`, `verify`,
`investigate`, and `review`. The system prompt lists when each applies. The
model loads a body with the `read_skill` tool. Saying "just do it" skips the
design gate only. `/grill` is an interview the user starts. It can write
`GLOSSARY.md` and a sparse ADR. It is not in the skill index, and `read_skill`
will not load it.

### Eval gates

`lmloop eval` with no gate flag still prints usage gaps from `~/.lmloop/usage.jsonl`.
`lmloop eval --abstention` is the separate Act/Abstain/Pair report on fixture pairs.
The assertion gates do not call a model:

| Command | What it checks | Failure |
|---|---|---|
| `lmloop eval --gate commit` | Layer 1: JSON shape, Python syntax, graph DSL, tool arguments, span shape | any miss |
| `lmloop eval --gate pr` | Layers 1–3, including tool order, abstention, and rubric scores | pass rate drops by more than 2% |
| `lmloop eval --gate nightly` | Layers 1–4, including prompt distractors and schema mutations | alert (the scheduled job goes red) |
| `lmloop eval --gate harness-adopt` | Golden cases tagged `eval` (layers 1–3) plus validation abstention Act/Abstain | pass rate or abstention drops by more than 2% |
| `lmloop eval --harness-report [--run PATH]` | Execution summary for harness editors (no model call) | n/a (opt-in artifact) |

Cases live in `lmloop/evals/golden/cases.json`. Each `act()` also writes a local
trace under `~/.lmloop/traces.jsonl` and queues it for `lmloop eval --drain`.
Failures are anonymized into `~/.lmloop/evals/golden_inbox.jsonl` for review.
`LMLOOP_TRACE=0` or `LMLOOP_USAGE=0` turns tracing off. Details:
[docs/archived/DESIGN_ASSERTION_DRIVEN_EVALS.md](docs/archived/DESIGN_ASSERTION_DRIVEN_EVALS.md).

### Creating skills

```bash
lmloop skills new <name> [brief…]
# or in the REPL:
/skills new <name> [brief]
```

lmloop asks the model to draft a skill playbook, prints the markdown for review,
then saves to `~/.lmloop/skills/<name>.md` only if you confirm with `y`.
User skills override packaged ones with the same name and show as `(user)` in
`lmloop skills`. They are available immediately as `lmloop skill <name>` and `/name`.


### Project memory commands

These are easy to mix up. **Peek** (read-only) vs **write** vs **reload**:

| Command | What it does | Read / write |
|---------|--------------|--------------|
| `lmloop memory` / `memory list` | **Dashboard**: memory HUD, top learnings and decisions, hints for `/context` and `/memory dump`. | Peek |
| `lmloop memory [query]` | Search learnings by keyword. | Peek |
| `lmloop memory decisions` | Top active decisions (ID, decision, rationale). | Peek |
| `lmloop memory dump` | Readable view of the decisions, learnings, and checkpoint injected into the prompt. | Peek |
| `lmloop memory kg` | Peek **knowledge graph** stats (`use_graph` must be true). `memory graph` is a deprecated alias. | Peek |
| `lmloop memory index` | Show derived memory index backend, size, and doc counts (`memory_index` config). | Peek |
| `lmloop memory reindex` | Delete and rebuild `index.sqlite3` from JSONL (learnings, decisions, sessions, run handoffs). | Write |
| `lmloop memory audit` | Run the `learn` skill. In the REPL, `/memory audit` and `/learn` use a side session so the live thread stays unchanged. | Write |
| `lmloop memory canvas` | Read-only knowledge canvas. A TTY with `prompt_toolkit` opens the full-screen view (`hjkl`, `+`/`-`, Tab, `/`, `t`, `g`, `r`, `q`); otherwise the text layout. | Peek |
| `lmloop memory reconcile` | Review `contradicts` clusters via a side session (`use_graph`). | Write |
| `lmloop graph propose <name>` | One no-tools draft from `lmloop flow` stats; unified diff; save on `y` only. `/graph propose <name>` is the same review. | Write |
| `lmloop decisions` | Deprecated alias for `memory decisions` (shows up to 30 rows). | Peek |
| `lmloop history [n]` | List **session transcript** files under `sessions/*.jsonl` (raw logs, not summarized). `n` is a positive count (default 15); a bad token is an error. | Peek |
| `lmloop memory mine [N]` | Mine the last N **session files** (default 3) and **write new learnings**. CLI never mines “this conversation.” REPL `/memory mine` can mine **this** session. `retro` / `/retro` are deprecated aliases. | Write |

In the REPL:

- **Peek:** `/memory` (dashboard: HUD + top learnings/decisions), `/memory dump` (injected memory only), `/context` (files in this thread, then injected memory). `/decisions` is deprecated — use `/memory decisions`. `/help` lists core commands; `/help all` lists restore, compact, undo, reconcile, etc. Headings, keys, and loaded paths are colored on a TTY. Checkpoints newer than 14 days are auto-injected. A Clock block and always-on steering are injected separately on every session and `/until` cycle. Each agent reply ends with a memory HUD: `[Mem: 3 learnings | 1 decision | graph: on | checkpoint: yes]`.
- **Write:** `/memory mine` with no arg mines **this session**; `/memory mine n` mines the last n **prior** session files (excludes the live log). `n` must be a positive integer. `/memory audit` and `/learn` curate via the learn skill in a side session (live thread unchanged). `/save [title]` writes a checkpoint file (live thread unchanged). A failed mine prints `memory mine did not finish` instead of the learnings path.

**Self-improvement (short loop):**

- **Mine** — `/memory mine` (this session) or `/memory mine 3` (prior session files). Expect `recall_memory`, then a saved-vs-skipped report. `/retro` is only a deprecated alias.
- **Curate** — `/learn` or `/memory audit`: inventory learnings, flag stale or duplicate keys.
- **Distill** — `/spirit distill` for a `meta` or `style` thought; promotion updates `self.md` / heuristics.
- **Improve** — `/improve`: one action gap from the eval report, smallest diff and test, no commit; then `lmloop eval --gate harness-adopt` before a harness PR.
- **Optional** — `/until --check '<cmd>' <goal>` (Dispatch / Assess / Evaluate / Propose; abstains when budget is exhausted). With `use_graph`, mine may add graph edges; `/memory reconcile` resolves `contradicts` pairs. `/ceo` for plan review and durable decisions. Full command list: `/help all` and `core/commands.py`.
- **Reload:** `/restore` reopens a session (shows last result, no new model turn) or a checkpoint handoff. `/compact` summarizes in a side thread; optional replace starts a new log.
- `/undo` drops the last user turn **in memory only** — the session JSONL is not trimmed.

`/history` + `/checkpoints` show global `#` indices that match `/restore`. A bad count is an error (it does not fall back to the default). CLI `lmloop history [n]` prints bare paths (no indices; default 15).

Inside the REPL:

| Command | Effect |
|---------|--------|
| `/skills` | list skills, or: new `<name>` [brief] to author one |
| `/ceo [plan]` | strategy / plan review (auto from `skills/ceo.md`) |
| `/review [scope]` | pre-landing code review |
| `/investigate [symptom]` | root-cause debugging; a command that already fails, then the fix |
| `/grill [plan]` | interview the user starts; can write `GLOSSARY.md` and a sparse ADR |
| `/learn [query]` | curate project learnings in a side session (same as `/memory audit`) |
| `/qa [scope]` | run tests and verify changes end-to-end |
| `/compact [focus]` | summarize thread in a side session; optional replace |
| `/undo` | drop the last user turn from the in-memory thread |
| `/skill <name> [task]` | run any skill prompt by name |
| `/history [n]` | list recent session logs (global `#` matches `/restore`; default 10; bad `n` errors) |
| `/checkpoints [n]` | list saved checkpoints (global `#` matches `/restore`; default 10; bad `n` errors) |
| `/restore [session\|checkpoint] <query> [fresh]` | reload a prior session (shows last result) or checkpoint; `fresh` copies a session into a new log |
| `/context` | files held in this conversation (full path on its own line), then injected memory (`/memory dump` is that memory view alone) |
| `/continue [message]` | resume after max_rounds, an interruption, or a paused `/graph` or `/until` this session started (`/new` does not resume a disk run; `lmloop graph` with no name / `lmloop until` with no goal still resume the latest open run) |
| `/until [--check cmd] [--keep cmd] <goal>` | isolated maker/checker loop. With no flags, lmloop derives a check plan from the goal and the project, shows it (`Enter` run, `e` edit, `s` checker only; no prompt when stdin is not a TTY), and baselines it once. A check that goes fail → pass finishes the run; an already-passing check becomes an invariant and the evaluator decides. `--check` / `--keep` skip inference. Then type to continue from a handoff |
| `/plan run <path>` | run an implementation plan (`status`, `finish --choice merge\|pr\|keep`, `finish --discard discard`). Same ledger as `lmloop plan`. Campaign JSON stays `/skill plan` |
| `/flow` | until/graph stats and suggestion rules (same report as `lmloop flow`) |
| `/graph <name>` | run a packaged or user workflow graph (`company` ships); `/graph propose <name>` drafts one (save on `y` only); `/continue` resumes a paused graph-run |
| `/save [title]` | checkpoint session for later restore |
| `/memory [list \| decisions \| dump \| query \| mine [n] \| kg \| index \| reindex \| canvas \| audit \| reconcile]` | dashboard or search; injected memory; mine this session (or last n prior files); knowledge-graph stats (`kg`); index status; text canvas; audit learnings in a side session; reconcile contradictions when `use_graph` |
| `/model <name>` | switch model, or list models with no argument |
| `/stats` | show token usage, session activity, and the memory HUD (learnings, decisions, graph, checkpoint) |
| `/new` | reset conversation (memory context re-injected) |
| `/rewind [n]` | list or bring back a thread replaced by `/new`, a restore, `/compact`, or an earlier rewind (last 10) |
| `/readonly [on\|off]` | plan mode: edit and shell tools are off; the model investigates and proposes |
| `/diff` | `git status` and `git diff --stat HEAD` for the workspace |
| `/permissions` | confirm settings, typed gates, MCP policy, hooks, readable roots, and recent declines |
| `/add-dir <path>` | let file tools (and MCP roots) read another directory this session |
| `/mcp [verb …]` | same verbs as `lmloop mcp` |
| `!<command>` | run a shell command yourself; its output joins your next message |
| `/transcript` | view rendered session in less (`q` to quit) |
| `/copy [transcript]` | copy last assistant answer to the clipboard (plain text, no live bar); `transcript` copies the full session as markdown |
| `/help [all]` | show core slash commands (`all` includes restore, compact, `/learn`, …) |
| `/quit` | exit (`/exit` and `/q` also work) |

Every file in `skills/` (except `system.md`) is also available as `/name` automatically. `/learn` and `/retro` are omitted from default `/` completion (use `/help all` or type the full name). `/retro` is a hidden alias for `/memory mine` (the `retro.md` playbook is what mining loads). Command consolidation notes: [docs/archived/DESIGN_COMMAND_CONSOLIDATION.md](docs/archived/DESIGN_COMMAND_CONSOLIDATION.md).

REPL UX (prompt_toolkit + rich):

- **Assistant replies** are rendered as markdown. Live preview grows with the answer up to the terminal and never shrinks; it only tails if it would overflow. When the stream ends, the preview is cleared and the full answer is printed once, wrapped at the terminal width (list items included, never cropped). Block quotes are body text (no `▌` gutter) so a mouse selection does not pick up a bar.
- **`/transcript`** pages the full session (rendered) through `less -R`; press `q` to return to the REPL. Block quotes render as body text (no `▌` gutter), so you can select-copy from the pager.
- **`/copy`** puts the last assistant answer on the clipboard as stored text. **`/copy transcript`** copies the full session as markdown source.
- **Prompt** shows `cwd · model ›` (decorative only) with a **bottom toolbar** for context fill / session tokens / turns.
- **Type `/`** (or Tab) for slash commands with blurbs, e.g. `/ceo — strategy / plan review…`.
- **Type `@`** for file paths. Project-relative names complete from the git-aware index (plus the current directory, including files git ignores). Prefixes `~/`, `/`, `./`, and `../` complete against the filesystem and show the resolved path in the menu. A unique directory (`@~/Downloads`) lists that directory’s contents — you do not have to type `/` to open it. `/` on a highlighted `@dir/` opens that listing and does not insert another slash. Names with spaces complete quoted (`@"Module 2.docx"`) and also resolve unquoted on submit when the file exists (`@~/Downloads/Module 2 Team.docx`). Typed `@path` tokens (including `~/…` and spaces) are colored in the input; duplicate slashes from completion (`@~//Downloads//file`) are collapsed. On every turn submit (freeform, `/skill`, `/name`, `/continue`, …), existing `@path` refs (`~/…`, absolute, `./`, `../`, quoted or unquoted paths with spaces, or current-dir relative) append a “Referenced files” block that lists **token → resolved path**. PDF, Office (`.docx`/`.xlsx`/`.pptx`), zip, and audio attachments inline extracted text in the message so the model does not need to `read_file` first. The model may still `read_file` / `list_dir` those attached paths **in place** this turn even if they sit outside the workspace — it must not copy them into the project first. Zip `@path`s list archive members. Missing tokens print `[no file at @…]` and are skipped. Image `@path`s are attached as native vision input when the loaded model is a VLM (`vision: auto` in config). Writing an attached outside path, or `cp`/`unzip` of an outside path into the workspace, asks for confirmation.
- **Ctrl-C** dismisses an open `/` or `@` completion menu first; with no menu, once shows “Ctrl-C again to exit”, twice exits. Ctrl-D exits immediately.
- **Post-turn footer** shows a context bar, token breakdown, rounds, tools, then a memory HUD `[Mem: 3 learnings | 1 decision | graph: on | checkpoint: yes]`.
- **Colors** for banners/tools when stdout is a TTY; disable with `NO_COLOR=1` or `lmloop config set color false`.
- **Streaming** is on by default (SSE). Tokens appear live as markdown (`rich.Live`); a spinner shows until the first token. Disable with `lmloop config set stream false`.
- **Context window** is auto-detected from LM Studio (`/api/v0/models`); override with `lmloop config set context_length 8192`.
- **Completion while typing** for `/` and `@` (no Tab required). Tab / Ctrl-Space still work.
- Prompt history is in `~/.lmloop/history` (↑/↓). Incremental Ctrl-R search is off (it conflicts with as-you-type completion).

## Architecture

```
┌────────────┐   /v1/chat/completions + tools   ┌───────────────┐
│  lmloop     │ ───────────────────────────────▶ │ LM Studio     │
│  CLI/REPL   │ ◀─────────────────────────────── │ (any model)   │
└─────┬──────┘        tool_calls                 └───────────────┘
      │ runs tools locally, feeds results back (multi-round loop)
      ▼
 shell · read/write/update/move/delete file · list_dir · find_files · search (rg)
 web_search · fetch_url · current_time · remember · log_decision · recall_memory
 task (subagent) · mcp_find_tools · mcp_call (MCP servers, stdio or HTTP)
 (ToolDef registry + commands.py + status.py as single sources of truth)
      │
      ▼
 ~/.lmloop/projects/<slug>/          (slug = git remote or dir name)
 ├── trash/<stamp>/…     pre-image backups before overwrite/edit/move/delete (14d)
 ├── learnings.jsonl     append-only; latest-wins dedup; confidence decay
 ├── decisions.jsonl     event-sourced; supersede retires old decisions
 ├── sessions/*.jsonl    full transcript history
 ├── checkpoints/*.md    resumable session handoffs
 ├── until/<ts>.jsonl    goal-loop run log (maker / check / eval)
 ├── graphs/<name>/<ts>.jsonl  workflow-graph run log
 ├── graph_nodes.jsonl   knowledge-graph nodes (when use_graph)
 └── graph_edges.jsonl   knowledge-graph edges (when use_graph)
```

Design choices, and why:

- **OpenAI-compatible REST, no SDK for the agent.** The multi-round tool loop
  is stdlib urllib. The REPL uses prompt_toolkit for reliable completion.
  Swap `base_url` to point at Ollama, llama.cpp server, or anything else
  OpenAI-compatible.
- **File-only memory, computed views.** Append-only JSONL means no corruption
  and no migrations; dedup/decay happen at read time. You can `cat`, grep, or
  hand-edit every piece of agent memory.
- **Bounded context injection.** Session start injects only the top-N learnings
  (confidence-decayed) and active decisions; the model pulls more on demand via
  `recall_memory`. Local models have small contexts — the budget is respected.
- **Self-learning is curated, not automatic.** The model saves learnings through
  an explicit `remember` tool with a quality bar (see `skills/retro.md`), and
  `lmloop memory mine` mines past transcripts. Noisy memory is worse than none.
- **Safety gates in code, not just prompt.** Destructive shell patterns
  (rm -rf, sudo, force-push, DROP TABLE…) require a y/n from you regardless of
  what the model wants, and so do overwriting, moving, or deleting an existing
  file (each is backed up to `trash/` first). Pipe/redirection confirms are off
  by default (set `confirm_shell_syntax true` to enable). Web content is fenced
  as untrusted data.
- **Surgical edits, not rewrites.** `update_file` replaces an exact snippet and
  returns a diff (echoed in the REPL); `write_file` only creates files and asks
  before overwriting. Local models no longer destroy a file by emitting half of it.
- **Autonomy without losing the gate.** `/until` and `/graph` auto-approve only
  the recoverable tier (backed-up file changes inside the workspace) and collect
  irreversible requests to one y/N at the end of the maker step — the run is not
  interrupted mid-thought, and nothing irreversible happens without you.

## Lineage

The memory schema, context-recovery flow, skill-prompt style, careful-command
gate, and injection fencing are distilled from
[gstack](https://github.com/garrytan/gstack)'s patterns, reduced to what a
local, single-user research loop needs.

## Extending

- **New skill:** `lmloop skills new <name> [brief]` (AI draft + confirm), or drop
  a markdown file in `~/.lmloop/skills/<name>.md` or `lmloop/lmloop/prompts/skills/<name>.md` —
  numbered steps, English conditionals, explicit report format. The first line
  is `# Skill: name — blurb`. The second line is `Use when:` (the situation,
  not the steps). That line is what the system prompt indexes. A line
  `Index: no` keeps the skill out of that index, and `read_skill` refuses it,
  so only `/name` can start it. A directory
  `name/SKILL.md` plus sibling files (for example `techniques.md`) is the same
  skill; `read_skill` loads the body, and `read_skill` with a part loads a
  sibling. A flat `name.md` wins over `name/SKILL.md` in the same directory.
  User files still override packaged ones. Immediately available as
  `lmloop skill <name>`, `/skill <name>`, and `/name`. `plan` is reserved for
  the implementation-plan command; the campaign playbook is `lmloop skill plan`.
- **Steering:** always-on markdown (not a `/name` skill). The standing harness
  is curiosity, learning, and growth; add a line only when it is that stance
  or a safety floor, and a tool, skill, or learning does not already say it.
  Drop `*.md` in `lmloop/lmloop/prompts/steer/`, `~/.lmloop/steer/`, or
  `<workspace>/.lmloop/steer/`. Files concatenate into the system prompt
  (packaged, then user, then project; later dirs can contradict earlier;
  same-name files add, they do not override).
  A Clock block (UTC date) is frozen at REPL session start and at each until/graph
  run so relative windows like "last 4 weeks" use that snapshot, not a
  training-cutoff year. `current_time` refreshes that clock in a long session.
- **New graph:** drop `~/.lmloop/graphs/<name>.md` (overrides packaged). Line-based
  `node` / `edge` markdown; see `lmloop/graphs/company.md`. Run with
  `lmloop graph <name>` or `/graph <name>`.
- **New tool:** add an impl + JSON-schema spec in `tools.py::build_tools`.
- **Different server:** `lmloop config set base_url http://localhost:11434/v1`
  (Ollama example), `lmloop config set model llama3.1`.
- **OpenRouter (remote):** set `base_url` to `https://openrouter.ai/api/v1`, supply an
  API key (`OPENROUTER_API_KEY` or `lmloop config set api_key …`), and set
  `auto_start_server false`. Full steps, privacy notes, and opt-in Docker sandbox:
  [docs/GUIDE_DOCKER_AND_OPENROUTER.md](docs/GUIDE_DOCKER_AND_OPENROUTER.md).

### Remote models and Docker sandbox

| Topic | Status | Doc |
|-------|--------|-----|
| **OpenRouter** / any remote OpenAI-compatible API | **Supported** via `base_url` + `api_key` / env | [GUIDE_DOCKER_AND_OPENROUTER.md](docs/GUIDE_DOCKER_AND_OPENROUTER.md) |
| **`--docker` execution sandbox** | **Opt-in** (host shell remains the default; no config key enables it) | Same guide + [DESIGN_SANDBOX_AND_VERIFICATION.md](docs/archived/DESIGN_SANDBOX_AND_VERIFICATION.md) |
| **Multi-agent company** on Docker + allowlisted OpenRouter models | **Shipped** (`lmloop --docker company run`) | [DESIGN_MULTI_AGENT_COMPANY.md](docs/archived/DESIGN_MULTI_AGENT_COMPANY.md) |
| **Long-horizon campaigns** (multi-day plan, reflection, coordination) | **Shipped** (`lmloop campaign`) | [DESIGN_LONG_HORIZON_PLANNING.md](docs/archived/DESIGN_LONG_HORIZON_PLANNING.md) |

Reference files (build / allowlist templates): `lmloop/sandbox/Dockerfile`,
`lmloop/company/openrouter_autonomous.yaml`.

### Config keys

Stored in `~/.lmloop/config.json`. `lmloop config show` lists current values;
zsh completion for `config set` is generated from these keys.

| Key | Default | Meaning |
|-----|---------|---------|
| `base_url` | `http://127.0.0.1:1234/v1` | OpenAI-compatible API root |
| `api_key` | *(empty)* | Bearer token for remote APIs; empty = none. Also `OPENROUTER_API_KEY` or `LMLOOP_API_KEY` |
| `model` | *(empty)* | Empty = first model the server reports |
| `max_rounds` | `60` | Tool-gather rounds per `act()` call; a tools-off answer follows if gather repeats a tool set or hits this budget |
| `eval_max_rounds` | `8` | Gather rounds for until/graph **eval** `act()` (maker still uses `max_rounds`) |
| `max_continue_nudges` | `2` | Auto-resume when the model narrates a next step without tools |
| `agent_read_budget` | `8` | Consecutive read-only gather rounds before a one-time nudge to act (`0` = off; resets on any edit or shell call; ignored in `/readonly`) |
| `chat_retries` | `2` | Retries with exponential backoff on transient HTTP 408/429/5xx or socket/pre-token stream drops (`0` = off) |
| `temperature` | `0.7` | Chat sampling temperature |
| `timeout_s` | `600` | HTTP timeout for chat completions (seconds) |
| `stream` | `true` | SSE tokens as they arrive; `false` waits for the full reply |
| `context_learnings` | `8` | Top-N learnings injected at session start |
| `context_decisions` | `6` | Top-N active decisions injected at session start |
| `confirm_shell` | `true` | Master switch: `false` disables **all** shell confirms |
| `confirm_destructive` | `true` | y/N for rm -rf, sudo, DROP TABLE, force-push, … |
| `confirm_shell_syntax` | `false` | y/N for pipes/redirection; off to avoid fatigue |
| `autonomous_gates` | `files` | Gates inside `until` / `graph` runs. `files`: auto-approve backed-up in-workspace overwrite/edit/move/delete, ask once per maker step for the rest. `none`: ask for everything. `all`: never ask (unattended only). |
| `autonomous_snapshot` | `git` | Before each maker step in `until` / `graph`, record a git snapshot under `refs/lmloop/` (temp index; does not touch your index). `off` disables; non-git workspaces skip silently. |
| `shell_timeout_s` | `120` | `run_shell` timeout |
| `web_timeout_s` | `30` | `web_search` / `fetch_url` timeout |
| `max_tool_output` | `12000` | Truncate tool results sent to the model (chars) |
| `tool_preview_limit` | `160` | Max characters on a tool-argument preview line |
| `diff_limit` | `60` | Max unified-diff lines shown for `update_file` |
| `check_output_limit` | `2000` | Max characters of until check-command output kept in the handoff |
| `history_preview_chars` | `120` | Max characters of the `lmloop history` / `/history` preview |
| `max_transcript_tool_chars` | `0` | `/transcript` tool rows. `0` means no limit |
| `web_search_concurrency` | `2` | In-flight `web_search` calls inside one parallel wave |
| `web_fetch_concurrency` | `4` | In-flight `fetch_url` calls inside one parallel wave |
| `local_read_concurrency` | `8` | In-flight local reads (`read_file`, `list_dir`, and the other read-only tools) inside one parallel wave |
| `file_edit_concurrency` | `6` | In-flight `write_file` / `update_file` calls on different paths inside one response |
| `max_tokens` | `8192` | Completion cap sent to the server so several file edits fit in one reply. `0` omits the field |
| `auto_start_server` | `true` | Run `lms server start` / `lms load` when nothing is listening |
| `color` | `true` | ANSI chrome; also honors `NO_COLOR=1` |
| `context_length` | `0` | `0` = auto-detect from LM Studio; else token window override |
| `context_reserve` | `2048` | Tokens reserved for the model reply on the fill bar |
| `until_max_steps` | `12` | Maker cycles per `until` invocation before pause (`/continue` or `lmloop until` with no goal resumes) |
| `until_control` | `off` | `off`, `budget`, or `meta` — budget visibility and compact run state for long until goals (`--control` overrides per run) |
| `until_mine` | `true` | After an until-run passes, mine learnings from its transcripts |
| `mine_on_exit` | `false` | When true, leaving the REPL mines the current session |
| `check_inference` | `auto` | `auto`: when `until` has no `--check` or `--keep`, derive a check plan from the goal, project files, repo docs, memory, and earlier runs. `off`: plain-language goals go straight to the evaluator |
| `until_baseline` | `auto` | `auto`: run the plan once before any work, drop commands that cannot start, and turn already-passing checks into invariants. `off`: a passing check finishes the run immediately. A keep that already fails ends the run as `abstain` (no maker step) |
| `sandbox_image` | *(empty)* | Digest-pinned image (`name@sha256:…`) written by `lmloop sandbox build`. Inert unless you passed `--docker`. A tag is rejected |
| `sandbox_network` | `bridge` | `bridge` (default), `none`, or `host`. Inert unless you passed `--docker`. `bridge` is not host isolation |
| `model_concurrency` | `auto` | Host-wide lock slots per `base_url`. `auto`: 1 for local/LM Studio, 4 for remote endpoints; or set an integer 1–8 |
| `run_token_budget` | `0` | Pause an until/graph run after this many tokens (`0` = off). `/continue` resumes |
| `eval_model` | `` | Model for checker/eval/proposal calls; empty = same as `model` |
| `memory_index` | `auto` | `auto`: FTS5 index when available, else scan; `on` requires FTS5; `off` disables |
| `recall_sessions` | `auto` | Include past session snippets in recall (`auto`: on for local `base_url`, off for remote) |
| `graph_max_steps` | `24` | Skill/until node entries per `graph` invocation before pause (`/continue` or `lmloop graph` with no name resumes). Mine and HITL gate do not count. |
| `graph_mine` | `true` | After a terminal graph pass (or an explicit `mine` node), mine learnings from its transcripts |
| `use_graph` | `false` | Opt-in knowledge-graph memory (`graph_nodes.jsonl` / `graph_edges.jsonl`; `/memory graph`, `/memory reconcile`) |
| `vision` | `auto` | Attach images to chat when the loaded model is a VLM. `auto` uses LM Studio’s native models API (not the model name). `true` / `false` override. |
| `company_remote` | `false` | Allow `lmloop company run` against loopback or a non-OpenRouter host. Default company mode requires a remote OpenRouter `base_url` |
| `company_models_allowlist` | *(empty)* | Comma-separated model ids added to `company/openrouter_autonomous.yaml`. Company chat calls outside that union fail before HTTP |
| `use_spirit` | `true` | Inject the project spirit charter (and `self.md` when it exists) ahead of fenced memory |
| `spirit_actions` | `true` | Append `spirit/actions.jsonl` after tool calls. Turn off on a shared machine |
| `spirit_distill_after_mine` | `false` | After an until mine, write `spirit/pending_distill.json` for `/spirit distill` |
| `spirit_remote` | `false` | When true, a remote `base_url` also receives `self.md`. Otherwise only the seed charter is sent |
| `campaign_daily_reflect` | `true` | On `campaign resume`, append a daily tick when the UTC date changed |
| `campaign_end_of_day_utc` | *(empty)* | Hour 0–23 UTC. When set, resume pauses after that hour until the next UTC date |
| `campaign_max_days` | `30` | Resume refuses after this many days until `lmloop campaign extend` |
| `mcp_enabled` | `true` | Offer configured MCP servers to the model (`mcp_find_tools`, `mcp_call`) and list them in the system prompt |
| `mcp_tool_mode` | `lazy` | `lazy`: two MCP tools for every server. `eager`: also one `mcp__server__tool` row per cached tool (up to 40) |

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| No context bar / `limit unknown` in `/stats` | LM Studio native API unreachable; set `lmloop config set context_length <n>` to match your loaded model |
| OpenRouter HTTP 401 | Set `OPENROUTER_API_KEY` or `lmloop config set api_key …`; confirm `base_url` is `https://openrouter.ai/api/v1` |
| `lms` errors with OpenRouter | `lmloop config set auto_start_server false` — remote endpoints do not use LM Studio |
| `prompt_toolkit` import error | Re-run `bash lmloop/setup-lmloop.sh` (creates `lmloop/.venv`) |
| Zsh completion missing | Ensure `lmloop` is on `PATH`, then re-source `~/.zshrc` (or run `lmloop completion zsh`) |
| `lmloop --skill …` fails | `--skill` was replaced by the subcommand: `lmloop skill <name> [task]` |
| `DENIED` on shell commands | Destructive patterns require typing `y`. Pipes/redirection only if `confirm_shell_syntax` is true. `confirm_shell false` disables all confirms. |
| `DENIED: the user declined to overwrite …` | `write_file` on an existing file asks first. Say `y`, or let the model use `update_file` (the intended path for edits). |
| A file was overwritten or deleted by mistake | The tool result and the dim REPL line cite the backup under `~/.lmloop/projects/<slug>/trash/<stamp>/`. Copy it back (or ask the model to `move_file` it back). Backups are pruned after 14 days. |
| Autonomous run damaged the workspace | Each maker row in `until/<ts>.jsonl` or `graphs/<name>/<ts>.jsonl` may include `snapshot_ref` (`HEAD` or `refs/lmloop/...`). Restore with `git restore --source=<ref> -- .` or `git checkout <ref> -- <path>`. Refs older than 14 days are pruned; `git push` does not send `refs/lmloop/*` by default. `git push --mirror` would, so do not mirror a repo that still has those refs |
| `--docker` exits before the first token | Preflight failed: Docker CLI missing (`LMLOOP_DOCKER`), daemon down, image not a local `@sha256:` digest, workspace is `/` or `$HOME`, another sandbox already has this workspace, or a published port is busy on `127.0.0.1`. `lmloop sandbox status` shows the mode. `bridge` does not isolate the host |
| Checks pass on the host and fail under `--docker` | Host `.venv` / `node_modules` are shadowed by named volumes. Install dependencies inside the container, or `lmloop sandbox reset --deps` to drop those volumes. A registry mirror belongs in the Docker daemon config; lmloop does not wrap `docker pull` |
| `/until` keeps asking y/N | Recoverable file ops auto-approve by default; the ask is for destructive shell or outside-workspace writes, once per maker step. `lmloop config set autonomous_gates all` silences it for unattended runs; `none` asks for everything. |
| `until` runs the wrong check | The plan is printed before the first cycle. Press `e` to edit it, or pass `--check` / `--keep`. `lmloop config set check_inference off` leaves plain-language goals to the evaluator. `until_baseline off` makes a passing check finish the run immediately. |
| Tools can't read `/etc/...` | File tools are scoped to the session workspace unless you `@`-attached the path this turn or ran `/add-dir` |
| MCP server missing from `lmloop mcp` | A project server waits for `lmloop mcp approve`; a `${VAR}` it needs is unset (the list says which); or it is disabled (`lmloop mcp enable <name>`). Server stderr is in `~/.lmloop/projects/<slug>/cache/mcp/logs/<name>.log` |
| `HTTP 401 … (set an Authorization header)` from an MCP server | `lmloop mcp add -H 'Authorization: Bearer ${TOKEN}' …` and export `TOKEN`. OAuth sign-in is not supported |
| Same `run_shell` / tool args every round | Gather hit a repeated tool set. lmloop writes one tools-off answer (`repeated tools — writing final answer`). `/continue` starts a new turn. |
| "Let me write the file" then the prompt returns | Thinking loop was halted and used to be treated as the answer. Now you should see `thinking loop — continuing…` and gather resumes, unless a long draft is already on screen (`model stopped without finishing`). |
| Same report prints twice with `thinking loop — continuing…` | Similar table rows used to look like a thinking loop, then gather asked the model to start over. Content now halts on exact repeats only; a halted draft is kept unless the last line still says "let me…". |
| Same "Let me write it up" line stacking while a tool runs | Live preview used to stay open while tool arguments streamed (minutes for `write_file`). lmloop now closes the live view when tools start and shows the spinner until the tool line. |

## Safety

File tools (`read_file`, `write_file`, `update_file`, `move_file`, `delete_file`,
`list_dir`, `find_files`, `search_files`) are constrained
to the workspace directory captured at session start. Relative paths are resolved
against that directory (not `$HOME`); the ⚙ tool line prints each resolved path in full on the next line (a long name is not cut off with `...`).
MCP results are fenced as untrusted like web pages; MCP tools that may change
external state ask first unless `.lmloop/mcp.policy.json` allows them, and are
refused outright in `/readonly` and in read-only helpers. Project `.mcp.json`
servers never start before you approve them, and hooks load only from
`~/.lmloop`.
Paths the user `@`-attached this turn are readable even outside the workspace;
read them in place (zips list members). Writes to those outside paths, and
copy/extract of outside files into the workspace, require confirmation.
Overwriting, moving, or deleting an existing workspace file asks y/N and first
copies the file to `~/.lmloop/projects/<slug>/trash/<stamp>/<path>`; `update_file`
(exact-snippet edit, returns a diff) backs up too but does not ask. In `/until`
and `/graph` runs those backed-up file ops auto-approve, while destructive shell
and outside-workspace writes are denied during the step and offered as one y/N
afterwards (`autonomous_gates`).
Images from `@` / `read_file` attach as vision
input when `vision` is `auto` (LM Studio VLM flag) or `true`.
Shell commands without pipes
run via `exec` (no shell) with that directory as `cwd`. Destructive patterns
require explicit user confirmation; pipes/redirection do not unless you set
`lmloop config set confirm_shell_syntax true`. The default executor is the
host. `--docker` / `--docker-persist` move **those shell commands and the
check plan** into one container for the process; file tools and the model
client stay on the host. `sandbox_network: bridge` publishes test ports on
`127.0.0.1` only (3000–3010 and 8000–8010) and still allows egress and
reachability of host services bound to `0.0.0.0`. `none` drops the network.
`host` is an explicit Linux/WSL2 opt-in that shares the host network
namespace. No config key turns the sandbox on. HTTPS fetches verify TLS certificates.
`lmloop company run` is a second opt-in on top of `--docker`: an orchestrator
on the host and up to two workers, each on a git worktree under
`.lmloop/worktrees/`. It requires an OpenRouter `base_url` (or
`company_remote`) and refuses model ids outside the packaged allowlist plus
`company_models_allowlist`. Workers do not write learnings; milestone gates
run on the integration worktree first. `ceo`, `retro`, `plan`, and `mine`
stay on the host. Campaigns (`lmloop campaign`) keep a separate plan and
board from learnings. Spirit (`use_spirit`) injects the seed charter and an
optional `self.md` before fenced memory; `/spirit distill --patch` promotes
thoughts. Parallel local agents stay off.
`remember` appends to `~/.lmloop/projects/<slug>/learnings.jsonl` (slug = git remote
or directory name).
