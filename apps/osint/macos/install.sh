#!/bin/sh
# Build the Finder app for an existing OSINT runtime.
set -eu
exec /usr/bin/python3 "$(dirname "$0")/install_app.py" "$@"
