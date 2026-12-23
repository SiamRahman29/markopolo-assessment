#!/bin/sh
# On the server, in /opt/support-agent:  ./deploy.sh <release>
# Starts a release; if it does not become healthy, puts the previous one back and fails.
# Rolling back by hand is the same command with an older release.
set -eu
cd "$(dirname "$0")"
new=$1
old=$(cat .release 2>/dev/null || true)

up() {
  RELEASE=$1 docker compose --profile public pull -q app &&
  RELEASE=$1 docker compose --profile public up -d --no-build --wait --wait-timeout 120
}

if up "$new"; then
  echo "$new" > .release
  echo "running $new"
  exit 0
fi
docker compose logs --tail 50 app || true
if [ -n "$old" ]; then
  echo "release $new is not healthy, going back to $old"
  up "$old"
fi
exit 1
