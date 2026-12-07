# Legal Module Instructions (`modules/legal/`)

- `modules/legal/` holds legal-specific business logic (`caseorg_legal`) and screens (`@caseorg/legal-web`).
- May depend only on `core` and `shared`. Never import from other product modules or `apps/`.
- **Privilege and immutability:**
  - Privilege is a user-only "not for court" classification; cloud AI refuses privileged items by default unless explicitly overridden and logged.
  - Originals, filed pleading versions, and frozen binder editions are read-only.
  - AI tools only propose (proposals, snippets, memo drafts); they never overwrite user records directly.
- **Legal research rules:**
  - Never contact CanLII from the server.
  - Outbound case-law search and AI search remain off by default (`ResearchSettings`).
  - Notes (`Authority.notes`, `AuthorityNote`, `SectionNote`, `CitingCaseReview.note`) are never sent to AI.
  - Every new model must be classified in `core/caseorg_core/sync/registry.py`.
