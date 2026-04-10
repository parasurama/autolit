#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmpdir="$(mktemp -d "${TMPDIR:-/tmp}/autolit-smoke.XXXXXX")"
trap 'rm -rf "$tmpdir"' EXIT

collection="${AUTOLIT_SMOKE_COLLECTION:-testcollection}"

echo "[1/5] Installing autolit tool from $repo_root"
uv tool install --force "$repo_root" >/dev/null

echo "[2/5] Initializing temp workspace with collection '$collection'"
autolit init "$collection" --root "$tmpdir" --force >/dev/null

echo "[3/5] Running doctor"
autolit doctor --root "$tmpdir/literature" >/dev/null

echo "[4/5] Checking status"
autolit status --json --root "$tmpdir/literature" >/dev/null

echo "[5/5] Running sync"
autolit sync --quiet --json --root "$tmpdir/literature" >/dev/null

echo "Smoke test passed."
