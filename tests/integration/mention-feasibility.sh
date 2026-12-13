#!/bin/sh
# Compare spaCy phrase matching with the app's dictionary matcher on synthetic passages (M3 feasibility).
# Installs the pinned, hash-checked spaCy set into a disposable volume (needs package index access), then runs
# the comparison in a container with no network, a read-only root and no database or vault.
set -eu
cd "$(dirname "$0")/../.."
image=${CASE_DEV_IMAGE:-caseorg-legal-server:dev}
case "$image" in
    caseorg-legal-server:dev|caseorg-legal-server:dev-*) ;;
    *) echo "Use a local Cortex Case development image." >&2; exit 2 ;;
esac
docker image inspect "$image" >/dev/null
volume=$(docker volume create "mention-feasibility-$$")
trap 'docker volume rm "$volume" >/dev/null' EXIT
trap 'exit 1' INT TERM HUP
docker run --pull=never --rm -u 0 -v "$volume:/deps" \
    -v "$PWD/tests/integration/requirements-spacy-feasibility.txt:/requirements.txt:ro" "$image" \
    sh -ec 'python -m pip install --quiet --disable-pip-version-check --root-user-action=ignore --no-deps --require-hashes \
        --only-binary=:all: --target /deps -r /requirements.txt; chown -R 1000 /deps'
docker run --pull=never --rm --network none --read-only --tmpfs /tmp -v "$volume:/deps:ro" \
    -v "$PWD/core:/src/core:ro" -v "$PWD/tests/integration:/integration:ro" "$image" \
    python -I -B /integration/mention_feasibility.py --deps /deps --core /src/core
