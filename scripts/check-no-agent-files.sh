#!/bin/sh
# Fails if any personal AI agent config, instruction file or skill is tracked or staged.
# Only the owner-maintained official instruction files are allowed (governed by CODEOWNERS).
#
#   scripts/check-no-agent-files.sh            check the index (tracked + staged files)
#
# Used by .githooks/pre-commit (enable once per clone: git config core.hooksPath .githooks)
# and by CI on every pull request. Keep the pattern in step with the AI agent block in .gitignore.
set -eu

ALLOWED='^(AGENTS\.md|CLAUDE\.md|core/AGENTS\.md|modules/legal/AGENTS\.md|shared/AGENTS\.md)$'

PATTERN='(^|/)(\.claude|\.codex|\.gemini|\.cursor|\.windsurf|\.cline|\.roo|\.continue|\.kiro|\.opencode|\.junie|\.hermes|\.agents?)/'
PATTERN="$PATTERN"'|(^|/)(CLAUDE\.md|CLAUDE\.local\.md|AGENTS\.md|AGENTS\.override\.md|GEMINI\.md|SKILL\.md|\.mcp\.json|\.cursorrules|\.cursorignore|\.windsurfrules|\.clinerules|\.roomodes|opencode\.json)$'
PATTERN="$PATTERN"'|(^|/)\.aider[^/]*$'
PATTERN="$PATTERN"'|^skills/'
PATTERN="$PATTERN"'|^\.github/(copilot-instructions\.md$|instructions/|prompts/|chatmodes/)'

found=$(git ls-files --cached | grep -E "$PATTERN" | grep -Ev "$ALLOWED" || true)

if [ -n "$found" ]; then
    echo "Blocked: AI agent configs, instructions and skills must not be committed:" >&2
    echo "$found" | sed 's/^/  /' >&2
    echo "Remove them from the index (they stay on disk): git rm --cached <path>" >&2
    exit 1
fi
