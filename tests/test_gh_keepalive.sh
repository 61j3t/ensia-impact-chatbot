#!/usr/bin/env bash
# Tests for scripts/gh_keepalive.sh. Stubs `gh` on PATH, so nothing
# touches GitHub. Run: bash tests/test_gh_keepalive.sh
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$ROOT/scripts/gh_keepalive.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Fake gh: logs every call, answers from FAKE_* env vars.
mkdir -p "$TMP/bin"
cat > "$TMP/bin/gh" <<'FAKE'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case "$*" in
  *"/enable"*)              exit 0 ;;
  *"actions/workflows/"*)   echo "$FAKE_STATE" ;;
  *"/commits/main"*)        echo "headsha treesha $FAKE_COMMIT_DATE" ;;
  *"git/commits"*)          echo "newsha" ;;
  *"git/refs/heads/main"*)  exit 0 ;;
  *) echo "unexpected gh call: $*" >&2; exit 1 ;;
esac
FAKE
chmod +x "$TMP/bin/gh"

fails=0
run() {  # run <state> <commit-date>
  : > "$TMP/log"
  PATH="$TMP/bin:$PATH" FAKE_LOG="$TMP/log" FAKE_STATE="$1" FAKE_COMMIT_DATE="$2" \
    NOW_EPOCH="$(date -u -j -f %Y-%m-%dT%H:%M:%SZ 2026-10-04T00:00:00Z +%s)" \
    bash "$SCRIPT" > "$TMP/out" 2>&1
  echo $? > "$TMP/rc"
}
check() {  # check <name> <condition...>
  local name="$1"; shift
  if "$@"; then echo "ok   $name"; else echo "FAIL $name"; cat "$TMP/out"; fails=$((fails+1)); fi
}
called()     { grep -q -- "$1" "$TMP/log"; }
not_called() { ! grep -q -- "$1" "$TMP/log"; }
rc_zero()    { [ "$(cat "$TMP/rc")" = 0 ]; }

run active 2026-09-30T00:00:00Z
check "active + fresh: exits 0"            rc_zero
check "active + fresh: no enable"          not_called /enable
check "active + fresh: no commit"          not_called git/commits

run disabled_inactivity 2026-09-30T00:00:00Z
check "disabled: re-enables workflow"      called /enable

run active 2026-08-01T00:00:00Z
check "stale: creates empty commit"        called "git/commits"
check "stale: reuses head tree + parent"   called "tree=treesha"
check "stale: fast-forwards main"          called "git/refs/heads/main"
check "stale: never forces"                not_called "force=true"

exit $fails
