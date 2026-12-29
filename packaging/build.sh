#!/bin/bash
# Fabrique les deux versions dans dist/ (Docker requis). Usage : packaging/build.sh [linux|windows]
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . packaging/versions.env; set +a
mkdir -p dist
one() {
  docker build -q -t monitorip-$1 -f packaging/$1.Dockerfile $(sed -E 's/^([A-Z_]+)=.*/--build-arg \1/' packaging/versions.env) packaging
  docker run --rm -e VERSION -e JOBS -e OWNER="$(id -u):$(id -g)" -v "$PWD:/src:ro" -v "$PWD/dist:/out" monitorip-$1 bash /src/packaging/$1-build.sh
}
if [ $# -gt 0 ]; then one "$1"; else one linux; one windows; fi
