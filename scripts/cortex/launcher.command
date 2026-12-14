#!/bin/bash
# Keep this file next to the Server Updater folder.
set -eu
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")/Server Updater"
if ! python3 -EsB -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
  echo 'Install Python 3.9 or newer from python.org, then reopen the installer.'
  exit 1
fi
exec python3 -EsB installer.py --key "$PWD/publisher.pem"
