#!/bin/bash
# Commit whatever Syncthing/Obsidian changed in the vault since the last run.
# History lives outside the synced folder so it never reaches the phones.
set -euo pipefail
export GIT_DIR=/srv/vault/history.git GIT_WORK_TREE="/srv/vault/Arijits Notes"
cd "$GIT_WORK_TREE"
git add -A
git diff --cached --quiet || git commit -q -m "auto: $(date '+%Y-%m-%d %H:%M')"
