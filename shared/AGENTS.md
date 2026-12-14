# Shared UI Instructions (`shared/`)

- `shared/` holds presentational UI (`@caseorg/ui`), document/graph viewers (`@caseorg/viewers`), and the low-level HTTP/CSRF client (`@caseorg/api-client`).
- Must contain **no** product business logic and **no** hardcoded product names.
- Follow the workspace UI rules:
  - Resizable 3-panel shell (`Workspace`, `Rail`, `ListRow`); no Ant Design cards in workspaces.
  - Dense Inter 14px/20px typography, 12px minimum, colour tokens only, sentence case.
  - Never convey state by colour alone (always pair with an icon or visible word).
  - Every on-screen reference is a clickable `RefLink`, and browser Back/Forward must work (URL state).
