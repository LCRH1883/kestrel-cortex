# Cortex Case documentation

The docs are grouped by question: how it works, how to use it, and how to run it.

**New here? Read in this order:**
1. [../ARCHITECTURE.md](../ARCHITECTURE.md)
2. [architecture/overview.md](architecture/overview.md)
3. [guide/using-the-app.md](guide/using-the-app.md)
4. [operations/running.md](operations/running.md)
5. [../CONTRIBUTING.md](../CONTRIBUTING.md)

| Section | Doc | What it covers |
|---|---|---|
| **architecture/**: how it works | [overview.md](architecture/overview.md) | Components, Django apps, request flow, enforced data rules, background jobs, AI/MCP boundary, outbound network |
| | [sync-ids-and-labels.md](architecture/sync-ids-and-labels.md) | Sync identities (UUIDv7 identity map, triggers, tombstones), model registry, label blocks, pairing, two-way sync and conflicts |
| | [legal-research.md](architecture/legal-research.md) | Case-law research, browser button, legislation and citations: data model, every outbound host, switches, logging, rate guards, AI tools and guard, AI research memo |
| **guide/**: using it | [using-the-app.md](guide/using-the-app.md) | Importing evidence and chats, court documents, correspondence, privilege tags and drafts |
| | [legal-research.md](guide/legal-research.md) | Saving cases, case-law search, the browser button, AI suggestions, treatment checks, legislation, citing in drafts, AI research memo |
| **operations/**: running it | [running.md](operations/running.md) | Dev and production stacks, everyday commands, hardening checks, hearing packs, AI and mail connectors, chat import folder |
| | [backup-restore.md](operations/backup-restore.md) | Coordinated backup, verified restore, restore rehearsal, `verify_vault` |
| | [updates.md](operations/updates.md) | Docker Compose upgrades, paired installations, recovery checks and restore points |
| | [ci.md](operations/ci.md) | GitHub Actions and Forgejo checks, test shards, the upgrade test, and running the same checks locally |
| | [mcp-setup.md](operations/mcp-setup.md) | Scoped HTTP and stdio MCP servers for Codex, Claude Code and Hermes Agent |
