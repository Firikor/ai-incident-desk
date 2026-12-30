#!/usr/bin/env bash
# Publishes the page and stores the desk's memory and database. Those go to their own branch with no history, so the repository stays small.
set -euo pipefail
git config user.name "incident-desk"
git config user.email "incident-desk@users.noreply.github.com"
state=$(git hash-object -w data/state.json)
db=$(git hash-object -w data/desk.db)
tree=$(printf '100644 blob %s\tdesk.db\n100644 blob %s\tstate.json\n' "$db" "$state" | git mktree)
commit=$(git commit-tree "$tree" -m "Desk memory")
git push --quiet --force origin "$commit:refs/heads/desk-state"
git add docs
if ! git diff --cached --quiet; then
  git commit --quiet -m "Update reports"
  git pull --quiet --rebase origin "$(git branch --show-current)"
  git push --quiet
fi
