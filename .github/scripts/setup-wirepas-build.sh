#!/bin/sh
set -eu

sudo apt-get update
sudo apt-get install -y libcairo2-dev libgirepository-2.0-dev libsystemd-dev pkg-config "$@"

# PyGObject and the target environment both build pycairo. Parallel Poetry
# installers can read the cached wheel while the other is still writing it.
echo 'POETRY_INSTALLER_PARALLEL=false' >> "$GITHUB_ENV"
