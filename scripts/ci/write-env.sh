#!/bin/sh
# Writes a synthetic .env for CI at the repository root (compose reads ../../../.env). No secrets: every value
# is a throwaway for a database that lives only for the job. Refuses to overwrite an existing .env.
#
#   scripts/ci/write-env.sh
set -eu
cd "$(dirname "$0")/../.."
if [ -e .env ]; then
    echo ".env already exists; leaving it alone" >&2
    exit 1
fi
# A fresh random secret per run; nothing depends on its value.
secret=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
cat > .env <<ENV
DJANGO_SECRET_KEY=ci-$secret
DJANGO_DEBUG=1
POSTGRES_DB=caseorg
POSTGRES_USER=caseorg
POSTGRES_PASSWORD=ci-only-throwaway
TEST_DB_NAME=test_ci
DEMO_USERNAME=demo
DEMO_PASSWORD=ci-demo-throwaway
ENV
echo "wrote synthetic .env"
