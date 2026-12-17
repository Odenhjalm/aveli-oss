#!/usr/bin/env bash
# Run a selected test suite with the local backend interpreter and a clean environment.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
interpreter="$root/backend/.venv/bin/python"
if [[ ! -x "$interpreter" ]]; then
    printf '%s\n' 'Install the local backend interpreter before invoking the test runner.' >&2
    exit 1
fi
exec env -i PATH="/usr/bin:/bin" HOME="$root" \
    AVELI_BACKEND_TEST_PROCESS=1 APP_ENV=local \
    AVELI_ENV_SOURCE_AUTHORITY=process AVELI_SETTINGS_ENV_FILE_PROFILE=disabled \
    "$interpreter" -m pytest "$@"
