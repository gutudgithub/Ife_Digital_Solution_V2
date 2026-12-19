#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
: "${RESTIC_REPOSITORY:?Set an initialized offsite restic repository}"
: "${RESTIC_PASSWORD_FILE:?Supply the external password file}"
case "$RESTIC_REPOSITORY" in s3:https://*|sftp:*|rest:https://*|b2:*|azure:*|gs:*) ;; *) echo 'Remote repository required' >&2; exit 1;; esac
pg() { docker compose --env-file .env.production -f compose.production.yaml exec -T db "$@"; }
pg pg_dump -Fc --no-owner --no-acl -U ife ife | restic backup --tag ife-db --stdin --stdin-filename ife.dump
restic dump --tag ife-db latest /ife.dump | pg pg_restore --list >/dev/null
