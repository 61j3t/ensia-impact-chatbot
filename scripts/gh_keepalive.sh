#!/usr/bin/env bash
# Keeps the GitHub keepalive workflow from being auto-disabled.
#
# GitHub disables scheduled workflows after 60 days with no repo
# activity. When that happens the HF Space falls asleep and the bot
# stops replying. Run this daily (launchd on the Mac, see
# scripts/com.ensia.gh-keepalive.plist). It:
#   1. re-enables the workflow if GitHub disabled it for inactivity
#      (a manual disable is left alone);
#   2. pushes an empty "chore: keepalive" commit to main through the
#      GitHub API once the last commit is MAX_AGE_DAYS old. The API
#      route never touches the local checkout, but origin/main moves:
#      run `git pull` before your next push.
# On any failure it shows a macOS notification. macOS only (date -j).
set -euo pipefail

REPO="${REPO:-61j3t/ensia-impact-chatbot}"
BRANCH="${BRANCH:-main}"
WORKFLOW="${WORKFLOW:-hf-keepalive-sync.yml}"
MAX_AGE_DAYS="${MAX_AGE_DAYS:-30}"
NOW_EPOCH="${NOW_EPOCH:-$(date -u +%s)}"
NOTIFY="${NOTIFY:-osascript}"  # tests set NOTIFY=: to stay silent

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }
on_error() {
  log "ERROR: keepalive failed (line $1). See ~/Library/Logs/ensia-gh-keepalive.log"
  "$NOTIFY" -e 'display notification "Keepalive failed. Check ~/Library/Logs/ensia-gh-keepalive.log" with title "ENSIA bot"' || true
}
trap 'on_error $LINENO' ERR

state="$(gh api "repos/$REPO/actions/workflows/$WORKFLOW" --jq .state)"
case "$state" in
  active) log "workflow active" ;;
  disabled_inactivity)
    gh api -X PUT "repos/$REPO/actions/workflows/$WORKFLOW/enable" > /dev/null
    log "workflow was '$state' -> re-enabled" ;;
  *) log "workflow is '$state' -> left alone" ;;
esac

head="$(gh api "repos/$REPO/commits/$BRANCH" \
  --jq '.sha + " " + .commit.tree.sha + " " + .commit.committer.date')"
read -r head_sha tree_sha commit_date <<< "$head"
commit_epoch="$(date -u -j -f %Y-%m-%dT%H:%M:%SZ "$commit_date" +%s)"
age_days=$(( (NOW_EPOCH - commit_epoch) / 86400 ))

if [ "$age_days" -lt "$MAX_AGE_DAYS" ]; then
  log "last commit $age_days d ago (< $MAX_AGE_DAYS) -> nothing to do"
  exit 0
fi

new_sha="$(gh api -X POST "repos/$REPO/git/commits" \
  -f message="chore: keepalive (keeps scheduled workflow enabled)" \
  -f tree="$tree_sha" -f "parents[]=$head_sha" --jq .sha)"
gh api -X PATCH "repos/$REPO/git/refs/heads/$BRANCH" \
  -f sha="$new_sha" -F force=false > /dev/null
log "last commit $age_days d ago -> pushed keepalive commit $new_sha"
