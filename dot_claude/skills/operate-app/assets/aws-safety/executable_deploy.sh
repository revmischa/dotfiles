#!/usr/bin/env bash
# Preview, guard, deploy: infra/safety/deploy.sh <stage> <folder of the Next.js app>
#
# The preview builds the site. The deploy then ships that build instead of making another, so what
# was checked is what goes out and the check costs seconds, not a second build. Keep this file the
# same in every app. To leave SST, change the two npx lines.
#
# With SITE_PREBUILT=1 it ships the .open-next folder that is already there (one the tests ran on).
# Only for a site whose build reads no setting that sst.config.ts provides, such as NEXT_PUBLIC_ ones.
set -euo pipefail
stage="${1:?usage: $0 <stage> <folder of the Next.js app>}" app="${2:?usage: $0 <stage> <folder of the Next.js app>}"
cd "$(dirname "$0")/../.."
[ -f "$app/package.json" ] || { echo "no app in $app" >&2; exit 1; }
built="$app/.open-next/open-next.output.json"

if [ "${SITE_PREBUILT:-}" = 1 ]; then
  [ -s "$built" ] || { echo "SITE_PREBUILT is set but $app/.open-next isn't there" >&2; exit 1; }
else
  unset SITE_PREBUILT
  rm -rf "$app/.open-next" # so that only a build made below can be shipped
fi
node infra/safety/guard.mjs -- npx sst diff --stage "$stage" --json
# The preview can't build when a setting the build needs isn't known yet, such as the address of
# something new. Then the deploy builds, as it always did.
if [ -s "$built" ]; then export SITE_PREBUILT=1; fi
npx sst deploy --stage "$stage"
