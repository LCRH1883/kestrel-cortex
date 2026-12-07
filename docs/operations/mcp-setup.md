# Case Organizer — Local Stdio MCP Setup

Case Organizer provides a local **stdio MCP server** (`python -m ai.mcp_server`) so desktop and agent clients—**Codex**, **Claude Code**, and **Hermes Agent**—can call the same scoped case-work tools without any internet-exposed MCP endpoint.

## 1. Mint a Scoped MCP Token

Create a revocable token in the Case Organizer UI (**AI → MCP Tokens**) or via API:

```bash
curl -X POST http://localhost:8000/api/ai/mcp-tokens \
  -H "Content-Type: application/json" \
  -d '{
    "name": "claude-code-c1",
    "proceeding_code": "C1",
    "destination": "hosted_ai"
  }'
```

### Choosing `destination`: `local_ai` vs `hosted_ai`

Every MCP token declares its **recipient profile** explicitly:

- **`hosted_ai`** (required for **Codex** and **Claude Code**, or any agent backed by a cloud LLM):
  - Even though the MCP server runs over localhost stdio, returned excerpts leave the machine when sent to a hosted model.
  - Items with active privilege assessments (`asserted`, `disputed`, `potential`) or non-shareable restrictions are **denied** at every tool call.
- **`local_ai`** (for **Hermes Agent** running against a local on-machine model):
  - Privileged items granted in the proceeding are allowed for local-only processing.
  - Sealed items and ungranted inbox items remain denied.

Tokens can be revoked at any time from **AI → MCP Tokens** or `POST /api/ai/mcp-tokens/<id>/revoke`; revocation takes effect immediately on the next JSON-RPC call.

## 2. Available Scoped Tools

Every tool is scoped to the token's proceeding, uses opaque references, and returns bounded structured JSON (no arbitrary filesystem or SQL access). Tools that return case material enforce `review.policy.decide(user, proceeding, ..., destination)` for every source at call time.

### Case tools

1. `search_case` — Hybrid keyword + embedding search over permitted passages and approved snippets.
2. `open_passage` — Bounded page/section reader for a permitted document version.
3. `get_claim_brief` — Claim summary, party positions, and destination-permitted evidence uses.
4. `list_evidence_uses` — Filtered list of permitted evidence uses in the proceeding.
5. `resolve_binder_location` — Forward/reverse binder leaf and exhibit label lookup.
6. `list_authority_pinpoints` — Legal authorities and paragraph/page pinpoints.
7. `propose_snippet` — Durably persist a candidate snippet backed by authoritative source anchor IDs.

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

## 3. Client Configuration Examples

Replace `<PATH_TO_REPO>`, `<CASEORG_MCP_TOKEN>`, and `<PROCEEDING_CODE>` with your local values. Never commit real tokens.

### Codex (`~/.codex/config.toml`)

```toml
[mcp_servers.case_organizer]
command = "docker"
args = [
  "compose", "-f", "<PATH_TO_REPO>/docker-compose.yml",
  "exec", "-T", "app",
  "python", "-m", "ai.mcp_server",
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
        "compose", "-f", "<PATH_TO_REPO>/docker-compose.yml",
        "exec", "-T", "app",
        "python", "-m", "ai.mcp_server",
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
      - "<PATH_TO_REPO>/docker-compose.yml"
      - "exec"
      - "-T"
      - "app"
      - "python"
      - "-m"
      - "ai.mcp_server"
      - "--proceeding"
      - "<PROCEEDING_CODE>"
    env:
      CASEORG_MCP_TOKEN: "<CASEORG_MCP_TOKEN>"
```

## 4. Verifying Locally

You can smoke-test the stdio server directly with JSON-RPC 2.0 lines:

```bash
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' \
  | CASEORG_MCP_TOKEN="<CASEORG_MCP_TOKEN>" docker compose exec -T app python -m ai.mcp_server --proceeding C1
```
