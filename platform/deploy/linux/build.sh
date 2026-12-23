#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || "$1" != /* ]]; then
    echo 'Usage: bash build.sh /absolute/path/to/new-release' >&2
    exit 2
fi
destination=$1
test ! -e "$destination"
[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]]
[[ $(python3.12 --version) == 'Python 3.12.10' && $(node --version) == 'v22.20.0' ]]
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

# Run only in a clean Linux build checkout with the pinned references available.
engine=vendor/tradingagents/locked-14413379
commit=1441337941cfca71085719daa1997cb3a4335694
if [[ ! -d ../references/TradingAgents && -f ../references/TradingAgents.bundle ]]; then
    git clone --no-checkout ../references/TradingAgents.bundle ../references/TradingAgents
fi
if [[ ! -f "$engine/package.json" ]]; then
    mkdir -p -- "$engine"
    git -C ../references/TradingAgents archive "$commit" | tar -xf - -C "$engine"
fi
npm --prefix "$engine" ci --ignore-scripts --no-audit --no-fund
npm --prefix "$engine" run build
python3.12 experiments/m0/verify_engine_build.py
# npm's executable symlinks are build-time shims and are excluded from bundles.
find "$engine/node_modules/.bin" -maxdepth 1 -type l -delete

npm --prefix frontend ci --no-audit --no-fund
npm --prefix frontend run typecheck
npm --prefix frontend run build

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
python3.12 -m venv "$work/resolve"
pip=("$work/resolve/bin/python" -m pip)
wheels=()
if [[ -n ${QUANTAI_WHEEL_SEED:-} ]]; then
    wheels+=(--find-links "$QUANTAI_WHEEL_SEED")
fi
"${pip[@]}" wheel "${wheels[@]}" --no-deps --wheel-dir "$work/gym" gym==0.26.2
qlib_wheels=("${wheels[@]}" --find-links "$work/gym")
qlib_lock=experiments/m0/requirements-qlib-linux-py312.lock.txt
if [[ ! -f "$qlib_lock" ]]; then
    "${pip[@]}" install "${qlib_wheels[@]}" --only-binary=:all: -r experiments/m0/requirements-qlib.in
    "${pip[@]}" freeze > "$work/qlib.lock"
    cp -- "$work/qlib.lock" "$qlib_lock"
fi
"${pip[@]}" download "${wheels[@]}" --only-binary=:all: -d "$work/api" -r backend/requirements.lock
"${pip[@]}" download "${qlib_wheels[@]}" --only-binary=:all: -d "$work/qlib" -r "$qlib_lock"
python3.12 backend/release_bundle.py create "$destination" --api-wheels "$work/api" --qlib-wheels "$work/qlib"
