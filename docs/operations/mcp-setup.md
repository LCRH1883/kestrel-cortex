# Cortex Case — MCP Setup (Streamable HTTP & Stdio)

Cortex Case exposes the same scoped case-work MCP tools over two transports:

1. **Streamable HTTP at `/mcp`** (recommended for clients that support HTTP MCP, and usable from inside sandboxed managed agents): authenticates strictly with `Authorization: Bearer <token>` against `McpToken` (never session cookies).
2. **Local stdio** (`python -m caseorg_core.ai.mcp_server`): for desktop and agent clients—**Codex**, **Claude Code**, and **Hermes Agent**—running alongside the container.

## 1. Mint a Scoped MCP Token

In **Settings → MCP tokens**, choose **Mint token**. Give the token a name, choose the
destination and select a proceeding to limit access to one case. Copy the token when it
appears. The app shows it only once.

The settings screen also shows the HTTP endpoint for this installation. The examples below
use the development web server at `http://127.0.0.1:5173/mcp`. Use the displayed URL if
your installation has a different address.

**Add to my Claude Code, Codex or Gemini** on the same screen gives ready commands for a `hosted_ai` token over HTTP.
They name the `CASEORG_MCP_TOKEN` environment variable and never contain the token. The desktop app
remembers its last port (`last-port` in its data folder) and uses it again at the next start, so the address normally
stays the same. If another program has taken the port, the app picks a free one and remembers that. An agent that cannot
connect while the app is open then has the old address: remove its entry and add it again with the command shown.
Remove the old entry even if you no longer use the agent, because it would send its token to whatever now has that port.

### Choosing `destination`: `local_ai` vs `hosted_ai`

Every MCP token declares its **recipient profile** explicitly:

- **`hosted_ai`** (required for **Codex** and **Claude Code**, or any agent backed by a cloud LLM):
  - Even when connecting over localhost, returned excerpts leave the machine when sent to a hosted model.
  - Items with active privilege assessments (`asserted`, `disputed`, `potential`) or non-shareable restrictions are **denied** at every tool call.
- **`local_ai`** (for **Hermes Agent** running against a local on-machine model):
  - Privileged items granted in the proceeding are allowed for local-only processing.
  - Sealed items and ungranted inbox items remain denied.

Tokens can be revoked at any time from **Settings → MCP tokens** or `POST /api/ai/mcp-tokens/<id>/revoke`; revocation takes effect immediately on the next JSON-RPC call. Each authenticated call updates `last_used_at` on the token.

## 2. Available Scoped Tools

Every tool is scoped to the token's proceeding, uses opaque references, and returns bounded structured JSON (no arbitrary filesystem or SQL access). Tools that return case material enforce `review.policy.decide(user, proceeding, ..., destination)` for every source at call time.

### Case tools

1. `search_case` — Hybrid keyword + embedding search over permitted passages and approved snippets.
2. `open_passage` — Bounded page/section reader for a permitted document version.
3. `get_claim_brief` — Claim summary, party positions, and destination-permitted evidence uses.
4. `list_evidence_uses` — Filtered list of permitted evidence uses in the proceeding.
5. `resolve_binder_location` — Forward/reverse binder leaf and exhibit label lookup.
6. `list_authority_pinpoints` — Legal authorities and paragraph/page pinpoints.
7. `propose_snippet` — Submit a snippet with source anchors for review.

`list_binder_sections` `{edition_id?}` lists the binders, or one edition's documents in order; a document the
destination may not receive keeps its place as `withheld`, without its name. `propose_binder_order`
`{edition_id, order, tabs?, rationale}` suggests another order for them; accepting it makes a new draft edition.

`list_rows_to_order` `{list, offset?}` gives the rows of the `evidence` list or the `chronology`, 200 at a time; a
document the destination may not receive, or an event resting on one, is `withheld`, without its name.
`propose_list_order` `{list, title, order, rationale}` suggests an order for them. Accepting it saves a view with that
order for the person who accepted it; no record is changed.

`propose_translation` `{label, version?, page?, language, text, rationale?}` suggests a translation of one page, or of
a whole short document when `page` is left out. Once accepted it is shown beside the original in the reader. A document
the destination may not receive is refused, and so are chats, which have translations of their own.

The other case proposal tools are `propose_claim`, `propose_position`, `propose_argument`,
`propose_evidence_use`, `propose_comment`, `propose_tag` and `propose_draft`. The app queues
proposals for review and applies them only after acceptance.

### Case-law and legislation tools

8. `search_case_law` — Search Canadian case law on A2AJ (external; legal concepts only, never case facts; needs case-law research turned on).
9. `read_case_law` — Read part of a decision's unofficial text from A2AJ by neutral citation.
10. `lookup_citation` — Offline: parse a citation or CanLII address and say whether it is already a saved authority.
11. `get_treatment` — Offline: the latest stored treatment check of a saved authority and the user's own reviews.
12. `propose_authority` — Suggest a decision to save as an authority (pending until the user accepts it).
13. `search_legislation` — Offline full-text search of imported federal, Ontario, British Columbia and Alberta Acts and Regulations (optional `jurisdiction`: ca, on, bc, ab).
14. `read_legislation_section` — Offline text of one section of an imported federal or provincial Act or Regulation (optional `jurisdiction`).

### Analysis tools

References look like `event:12`, `anchor:52`, `use:8`, `incident:INC-1`, `claim:A1`, `element:7`, `prop:P3`, `inference:I2`, `argument:5`, `party:<proceeding-party id>`. Unknown, foreign and hidden references all return the same error (`No such record in this proceeding.`). Lists hold at most 25 rows and quotes at most 1,000 characters; every answer says whether it was `truncated`.

Destination filtering: anything resting on a source the token's destination may not receive is **omitted, not redacted**: accounts, evidence uses and passages, and every relation, reasoning step, challenge or path hop that cites one. Counts, indicators, flags and `truncated` are recomputed afterwards, so under `hosted_ai` privileged, sealed or ungranted material leaves no trace. Nothing returned is a finding.

15. `get_incident_brief` `{incident}` — date span, member events by section, participants, allegations, cited passages and relations of one incident.
16. `get_event_context` `{event}` — one event's permitted accounts (each with its own wording and date), participants, relations, allegations, incidents, propositions and the user's priority review.
17. `get_issue_matrix` `{claim, element?}` — elements, propositions, supporting/contrary/context evidence with exact passages, reasoning steps, pinpoints and coverage gaps.
18. `find_relationship_paths` `{from, to, families?, max_depth ≤ 4, max_paths ≤ 5}` — shortest recorded connections on the relationship map (a navigation aid, not causation or strength).
19. `list_key_event_candidates` `{claim?, incident?, sort?, limit ≤ 25}` — raw structural indicators per event with the user's priority review shown apart.
20. `get_argument_proof` `{argument | claim | inference}` — reasoning steps, grouped premises, cited passages, challenges and review prompts.
21. `compare_source_statements` `{a, b}` — two permitted passages side by side with where the proceeding uses them.
22. `propose_graph_suggestion` — store one candidate (`{kind, payload, rationale, unresolved_questions, citations: [{ref, role}], idempotency_key}`) in the review queue. The server resolves every reference and takes quotes from the passage itself; nothing is created until the user accepts it.

## 3. Streamable HTTP Transport (`/mcp`)

`POST /mcp` speaks MCP JSON-RPC 2.0 over Streamable HTTP (`initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`) and dispatches through the exact same scoped tool layer (`documents/scope.py` and `review/policy.py`) as stdio.

- **Authentication:** `Authorization: Bearer <CASEORG_MCP_TOKEN>` only. Session cookies are ignored (missing, invalid, or revoked tokens return `401` with `WWW-Authenticate: Bearer`). Non-`POST` requests return `405`.
- **Loopback guard in desktop mode:** When `CASEORG_EDITION=desktop` (or `CASEORG_TARGET=desktop`), `/mcp` accepts requests only from loopback (`127.0.0.1` / `::1`) unless `MCP_HTTP_ALLOW_REMOTE=1` is explicitly set. In server mode behind Nginx (`apps/legal/server/nginx.conf`), remote clients are allowed over HTTPS.
- **Proceeding scope:** If the token is pinned to a proceeding, all tool calls run in that proceeding. For an unpinned token, pass `proceeding` in tool arguments or as `?proceeding=<CODE>` / `X-Caseorg-Proceeding: <CODE>`.
- **Sandboxed managed agent runs (external HTTP MCP bridge):** Managed CLI runs (`Claude Code`, `Codex CLI`, `Gemini CLI`) launched via `ai/services/agent_runner.py` inside the Linux Landlock sandbox connect to `/mcp` from outside the sandbox using `AGENT_MCP_URL` (default `http://127.0.0.1:8000/mcp`, `http://app:8000/mcp` in Docker Compose). A short-lived per-run `McpToken` is minted inside the worker immediately before process spawn, passed strictly via child environment variable `CASEORG_MCP_TOKEN` (never in argv, database rows, or the Django Q ORM queue), and revoked immediately in `finally:` alongside per-run scratch/config cleanup. The sandboxed process never inherits Django settings, DB credentials, `VAULT_DIR`, or `BACKUP_DIR`.
- **Per-run privilege overrides:** no longer available. Older `AgentPrivilegeOverride` records stay in the audit history and give no access: a `hosted_ai` token never reads items marked not for court, restricted or sealed.

### Streamable HTTP Client Configuration (Claude Code `.mcp.json`)

```json
{
  "mcpServers": {
    "case-organizer": {
      "type": "http",
      "url": "http://127.0.0.1:5173/mcp",
      "headers": {
        "Authorization": "Bearer <CASEORG_MCP_TOKEN>"
      }
    }
  }
}
```

### Verifying `/mcp` with `curl`

```bash
curl -sS -X POST http://127.0.0.1:5173/mcp \
  -H "Authorization: Bearer <CASEORG_MCP_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

## 4. Stdio Client Configuration Examples

Replace `<PATH_TO_REPO>`, `<CASEORG_MCP_TOKEN>`, and `<PROCEEDING_CODE>` with your local values. Never commit real tokens.
The client sets `CASEORG_MCP_TOKEN` for the `docker` process; `exec -e CASEORG_MCP_TOKEN` (name only, no value)
passes it on into the container, where the server reads it. Without it the server sees no token and refuses.

### Codex (`~/.codex/config.toml`)

```toml
[mcp_servers.case_organizer]
command = "docker"
args = [
  "compose", "-f", "<PATH_TO_REPO>/apps/legal/server/compose.yaml",
  "exec", "-T", "-e", "CASEORG_MCP_TOKEN", "app",
  "python", "-m", "caseorg_core.ai.mcp_server",
  "--proceeding", "<PROCEEDING_CODE>"
]

[mcp_servers.case_organizer.env]
CASEORG_MCP_TOKEN = "<CASEORG_MCP_TOKEN>"
```

### Claude Code (`.mcp.json` or `claude mcp add`)

```json
{
  "mcpServers": {
    "case-organizer": {
      "command": "docker",
      "args": [
        "compose", "-f", "<PATH_TO_REPO>/apps/legal/server/compose.yaml",
        "exec", "-T", "-e", "CASEORG_MCP_TOKEN", "app",
        "python", "-m", "caseorg_core.ai.mcp_server",
        "--proceeding", "<PROCEEDING_CODE>"
      ],
      "env": {
        "CASEORG_MCP_TOKEN": "<CASEORG_MCP_TOKEN>"
      }
    }
  }
}
```

### Hermes Agent (`~/.hermes/config.yaml`)

> Use a `local_ai` token **only** when Hermes Agent is configured to use a local on-machine model. If Hermes Agent routes to a hosted API, mint a `hosted_ai` token instead.

```yaml
mcp_servers:
  case_organizer:
    command: "docker"
    args:
      - "compose"
      - "-f"
      - "<PATH_TO_REPO>/apps/legal/server/compose.yaml"
      - "exec"
      - "-T"
      - "-e"
      - "CASEORG_MCP_TOKEN"
      - "app"
      - "python"
      - "-m"
      - "caseorg_core.ai.mcp_server"
      - "--proceeding"
      - "<PROCEEDING_CODE>"
    env:
      CASEORG_MCP_TOKEN: "<CASEORG_MCP_TOKEN>"
```

## 5. Verifying Stdio Locally

You can smoke-test the stdio server directly with JSON-RPC 2.0 lines:

```bash
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' \
  | CASEORG_MCP_TOKEN="<CASEORG_MCP_TOKEN>" docker compose -f apps/legal/server/compose.yaml \
      exec -T -e CASEORG_MCP_TOKEN app python -m caseorg_core.ai.mcp_server --proceeding C1
```

## 6. Managed agents sandbox

When Cortex Case starts Claude Code, Codex CLI or Gemini CLI itself (Settings › AI agents), each run is confined:

- **Their folder.** Homes, sign-ins, caches and scratch live in `AGENT_DATA_DIR` (`/agent-data`), never in the vault,
  backups or an evidence drive; agents refuse to start otherwise. See [running.md](running.md).
- **In-app installation and isolated sign-in.** From **Settings › AI agents**, you can download, update, or remove
  Cortex Case's own standalone copies of **Codex CLI**, **Claude Code** and **Gemini CLI** (SHA-256 verified into
  `AGENT_DATA_DIR/<agent>/versions/`). They stay separate from any copy already installed on the machine. Sign-in
  uses `AGENT_DATA_DIR/<agent>/home` (`CLAUDE_CONFIG_DIR` for Claude Code; `CODEX_HOME` with file-based credentials
  for Codex CLI) so credentials stay isolated from personal host profiles.
- **Gemini CLI** comes at the one version each app release was tested with, together with its own Node.js
  (`ai/services/gemini_cli.py`, `managed_node.py`; from `registry.npmjs.org` and `nodejs.org`, checked against
  SHA-256 values in the code before unpacking). npm is not installed or run. **Update to v…** appears when a new app
  release brings another version. It works with an API key only: Google ended personal Google-account sign-in for it
  on 2026-06-18. A copy you installed yourself is used when there is none in the app.
- **Case tools only** (the default): no shell and no file tools. Built-in tools are switched off by each CLI's own
  settings (Claude Code `--tools ""`; Codex `--sandbox read-only` and `features.shell_tool=false`; Gemini a per-run
  settings file whose list of allowed tools holds only the case tools), and the process runs inside a Linux Landlock
  sandbox (`ai/services/landlock_exec.py`) or, on macOS, a `/usr/bin/sandbox-exec` Seatbelt profile that denies
  reads of the vault, backups, evidence drives, and personal host agent folders (`~/.codex`, `~/.claude`, `~/.gemini`)
  and restricts writes to the agent's own home, cache, temp, and scratch folders.
- **Scratch file tools** (opt-in in Settings): file access is confined to the run's scratch folder (plus system
  program folders, the agent's own home, temp and caches). Shell stays off.
- **What the sandbox allows:** read and run system program folders and the agent's installed
  versions; use `/dev/null`, terminals and random devices; read and write its own home, temp, cache and the run's
  scratch folder. Nothing in the vault, backups, `/imports`, `/models`, or personal host agent profiles can be
  opened by the agent or any command it runs.
- **`enforced_by`.** Every launch spec reports `effective_capabilities.enforced_by`: `os-sandbox` (Linux Landlock or
  macOS Seatbelt plus the CLI settings), `cli-flags` (no OS sandbox available; only Claude Code with every built-in
  tool off), or the launch is refused with the reason. Settings › AI agents shows the same per agent, in words.
- **Case tools inside the sandbox.** A stdio MCP server started by the agent inherits the sandbox and cannot read
  the vault or the app's code, so the managed runner must reach the case tools from outside the sandbox (for
  example a socket or HTTP bridge to the app). The `docker compose exec` setup above is for agents you run
  yourself outside Cortex Case.
