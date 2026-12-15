#!/usr/bin/env bash
set -euo pipefail
[[ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$1")" == "$2" ]]
[[ "$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.title"}}' "$1")" == "CI fixture" ]]
echo "Loaded the expected $2 image."
