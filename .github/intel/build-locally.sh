#!/usr/bin/env bash
# Build Vorssaint for an Intel Mac on that Mac itself.
#
# Use this when the GitHub Intel runner is unavailable. It clones the upstream
# tag, points the build at x86_64, applies the Intel temperature fix and runs
# the project's own build script. Everything lands under $WORK, never in the
# repository this script ships with.
#
#   ./build-locally.sh              # latest upstream stable release
#   ./build-locally.sh v3.4.6       # a specific tag
#
# Requirements: Xcode Command Line Tools, git, python3.

set -euo pipefail

UPSTREAM="${UPSTREAM:-https://github.com/vorssaint/vorssaint-utils.git}"
TARGET="${VORSSAINT_TARGET:-x86_64-apple-macosx14.0}"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="${WORK:-${HOME}/vorssaint-intel-build}"

TAG="${1:-}"
if [ -z "${TAG}" ]; then
  TAG="$(git ls-remote --tags --refs "${UPSTREAM}" 'v*' \
    | awk -F/ '{print $NF}' | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1)"
fi
if [ -z "${TAG}" ]; then
  echo "could not work out the upstream tag; pass one explicitly" >&2
  exit 1
fi
echo "building ${TAG} for ${TARGET} in ${WORK}"

rm -rf "${WORK}"
git clone --quiet --depth 1 --branch "${TAG}" "${UPSTREAM}" "${WORK}"

cd "${WORK}"
/usr/bin/sed -i '' "s|^TARGET=\"arm64-apple-macosx14.0\"|TARGET=\"${TARGET}\"|" build.sh
grep -n '^TARGET=' build.sh

python3 "${HERE}/apply-intel-temperature-fix.py" --root "${WORK}"

./build.sh

BIN="build/stage/Vorssaint.app/Contents/MacOS/Vorssaint"
echo
echo "architectures: $(lipo -archs "${BIN}")"
echo "app: ${WORK}/build/stage/Vorssaint.app"

if [ -x ./Tools/make-dmg.sh ]; then
  ./Tools/make-dmg.sh || echo "the DMG step failed; the app bundle above is still usable" >&2
  ls -lh "${WORK}"/dist/*.dmg 2>/dev/null || true
fi

cat <<'TXT'

Next steps:
  cp -R build/stage/Vorssaint.app /Applications/
  open /Applications/Vorssaint.app

Then check the readings:
  ./build/Vorssaint --sensors | grep -E 'TC1C|TC2C|TC3C|TC4C|TCGC'

The first launch of an unsigned build: right-click the app, choose Open,
then Open again.
TXT
