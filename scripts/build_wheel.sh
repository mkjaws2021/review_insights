#!/usr/bin/env bash
# Builds and checks the wheel of the current commit, the same way on every CI host.
#
# Usage: bash scripts/build_wheel.sh VERSION DIRECTORY
#
# Builds from a clean copy of the commit, so uncommitted changes are left out and left alone.
set -euo pipefail

version=$1
mkdir -p "$2"
output=$(cd "$2" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

mkdir "$work/source"
git -c core.autocrlf=false archive HEAD | tar -x -C "$work/source"
cd "$work/source"

uv version --frozen "$version"
uv export --quiet --frozen --only-group build --no-emit-project \
  --output-file "$work/build-constraints.txt"
for copy in first second; do
  uv build --wheel --out-dir "$work/$copy" --require-hashes \
    --build-constraints "$work/build-constraints.txt"
done
cmp "$work"/first/*.whl "$work"/second/*.whl

# Elsewhere, or Python would import the source instead of the wheel
cd "$work"
installed=$(uv run --isolated --no-project --with first/*.whl python -c \
  "import review_insights, importlib.metadata as m; print(m.version('review_insights'))")
if [ "${installed%$'\r'}" != "$version" ]; then
  echo "The wheel reports version $installed instead of $version" >&2
  exit 1
fi

cp first/*.whl "$output"
cd first
sha256sum ./*.whl
