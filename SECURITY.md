# Security Policy

## Reporting a vulnerability

Please report security vulnerabilities privately through GitHub Security Advisories on `LCRH1883/kestrel-cortex`. Do not open public issues for undisclosed vulnerabilities.

## Data and evidence rules

- **Never** attach real case evidence, privileged correspondence, personal information, credentials, or production database dumps to issues, pull requests, or commits.
- Evidence vaults (`/vault/`), backups (`/backups/`), `.env` files, and database dumps are excluded from Git and enforced by pre-commit hooks and CI secret scanning.
- All tests and fixtures use synthetic data only.
- Access restrictions, privilege rules, and AI destination policies are enforced in the backend (`core/caseorg_core/documents/scope.py`, `core/caseorg_core/review/policy.py`, and PostgreSQL RLS), never only in the UI.
- Outbound legal research is off by default; CanLII is never contacted by the server.

## Supported versions

Security fixes are applied to `main` and the latest minor release of each active product (`legal/vX.Y.Z`).
