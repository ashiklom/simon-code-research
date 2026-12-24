#!/usr/bin/env bash
# Download the two Blender extensions (GPL, not vendored) and SeedThree's texture photos, pinned by hash/commit.
set -euo pipefail
cd "$(dirname "$0")/.." && mkdir -p tools
get() { # name sha256 file
  [ -d "tools/$1" ] && return
  local z; z=$(mktemp --suffix=.zip)
  curl -fsSL "https://extensions.blender.org/download/sha256:$2/$3" -o "$z"
  echo "$2  $z" | sha256sum -c --quiet
  mkdir "tools/$1" && python3 -I -m zipfile -e "$z" "tools/$1" && rm "$z"
}
get sapling 159b559d6502fa5b730f40b4fda993aa5ad3e734efa932175eec36e8d2319ec1 add-on-sapling-tree-gen-v1.3.4.zip
get mtree 698cf57c2fc9e695d241aea7d232493f48027b5930538e6062a6e9e320c9044a add-on-modular-tree-v5.6.0-linux-x64.zip
if [ ! -d tools/m_tree ]; then # the compiled core, usable without Blender
  python3 -I -m zipfile -e tools/mtree/wheels/*cp313*.whl tools/mtree-core && mv tools/mtree-core/m_tree tools/m_tree
fi
if [ ! -d tools/seedthree ]; then
  git -c advice.detachedHead=false clone -q --filter=blob:none --no-checkout https://github.com/SkyeShark/SeedThree tools/seedthree
  git -C tools/seedthree sparse-checkout set assets/bark assets/leaves && git -C tools/seedthree checkout -q 0b23e307c29b3182c3e8d318c30977a905f0d6a5
fi
