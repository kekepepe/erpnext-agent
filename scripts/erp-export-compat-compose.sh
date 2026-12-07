#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
project="${ERP_EXPORT_COMPOSE_PROJECT:?Set a dedicated erp_export_compat_* project name}"
[[ "$project" =~ ^erp_export_compat_[a-z0-9]{8,32}$ ]] || { echo 'Invalid compatibility project name' >&2; exit 2; }
export COMPOSE_DISABLE_ENV_FILE=1
export ERP_EXPORT_IMAGE_TAG="${project//_/-}"
export COMPOSE_PROFILES=""
exec docker compose -p "$project" -f phase0/compose.yaml -f phase0/compose.zh.yaml \
    -f phase0/export-compat/compose.yaml "$@"
