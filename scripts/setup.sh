#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

tools=(git uv openroad yosys iverilog vvp)
if [[ "$(uname -s)" == Darwin ]]; then
    tools+=(gmake gtime)
fi
for tool in "${tools[@]}"; do
    if ! command -v "$tool" >/dev/null; then
        printf 'Required tool is missing from PATH: %s\n' "$tool" >&2
        exit 1
    fi
done

orfs_revision=afbcb1afc4f7b8a9225fd1c63ae5159bb220282f
orfs_url=https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts.git
orfs_dir=.tools/orfs
mkdir -p "$orfs_dir"
if [[ ! -d "$orfs_dir/.git" ]]; then
    git init -q "$orfs_dir"
fi
if [[ "$(git -C "$orfs_dir" rev-parse HEAD 2>/dev/null || true)" != "$orfs_revision" ]]; then
    git -C "$orfs_dir" fetch --depth 1 "$orfs_url" "$orfs_revision"
    git -C "$orfs_dir" checkout --detach "$orfs_revision"
fi

if [[ ! -x .tools/venv/bin/python ]]; then
    uv venv --python 3.11 .tools/venv
fi
uv pip sync --python .tools/venv/bin/python scripts/requirements.txt
