#!/usr/bin/env bash
# commit_data.sh "<message>" <path>...  -  commit the files a workflow wrote and push them.
#
# The workflows overlap (GitHub starts scheduled runs late). When another run pushed in the
# meantime, a plain "git push" is rejected and everything this run fetched is lost, including
# which alerts were already sent. Here the run's files are put on top of the newest branch
# state as whole files (never merged line by line, so the JSON stays valid) and pushed again.
# portfolio_config.json: if it changed on the branch, that version is kept (it may be your edit).
set -euo pipefail

message="$1"; shift
branch="${GITHUB_REF_NAME:-main}"
git config user.name  "Portfolio Bot"
git config user.email "portfolio-bot@users.noreply.github.com"

base=$(git rev-parse HEAD)
git add -- "$@"
if git diff --staged --quiet; then echo "Nothing to commit"; exit 0; fi
git commit -q -m "$message"
mine=$(git rev-parse HEAD)

for attempt in 1 2 3 4 5; do
  if git push origin "HEAD:$branch"; then exit 0; fi
  echo "Push rejected (attempt $attempt): the branch moved on, applying this run's files on top"
  sleep "${PUSH_WAIT:-$((attempt * 3))}"
  git fetch -q --depth=50 origin "$branch"
  git reset -q --hard FETCH_HEAD
  while IFS= read -r file; do
    if [ "$file" = portfolio_config.json ] &&
       [ "$(git rev-parse "$base:$file")" != "$(git rev-parse "HEAD:$file")" ]; then
      echo "$file was changed on the branch: keeping that version"
      continue
    fi
    git checkout -q "$mine" -- "$file"
  done < <(git diff --name-only --diff-filter=AM "$base" "$mine")
  if git diff --staged --quiet; then echo "Already up to date"; exit 0; fi
  git commit -q -m "$message"
done
echo "Could not push after 5 attempts" >&2
exit 1
