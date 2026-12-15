#!/usr/bin/env bash
set -euo pipefail

# Match the versions that wrote the notebooks and the generated module index.
case "$NBDEV_VERSION" in
  2.1.3) tools=(nbdev==2.1.3 execnb==0.1.1 fastcore==1.5.17) ;;
  2.0.3) tools=(nbdev==2.0.3 execnb==0.0.9 fastcore==1.5.11) ;;
  *) echo "Unsupported nbdev version" >&2; exit 1 ;;
esac
case "$CHECK_EXPORTS" in
  true|false) ;;
  *) echo "check-exports must be true or false" >&2; exit 1 ;;
esac

case "${RENDER_DOCS:-false}" in
  true|false) ;;
  *) echo "render-docs must be true or false" >&2; exit 1 ;;
esac

environment=$(mktemp -d "$RUNNER_TEMP/nbdev.XXXXXXXX")
uv venv --python 3.12 "$environment"
# shellcheck disable=SC1091
source "$environment/bin/activate"
constraints="$GITHUB_ACTION_PATH/build-constraints.txt"
uv pip install --build-constraints "$constraints" -r "$constraints" \
  "${tools[@]}" ipython==9.19.1 -e '.[dev]'

require_clean() {
  if ! git diff --quiet HEAD --; then
    echo "::error::Tracked files changed during $1. Regenerate and commit them locally."
    git status --short --untracked-files=no
    exit 1
  fi
}

require_clean installation
nbdev_clean
require_clean nbdev_clean
if [[ "$CHECK_EXPORTS" == true ]]; then
  nbdev_export
  require_clean nbdev_export
fi
nbdev_test

if [[ "${RENDER_DOCS:-false}" == true ]]; then
  # Quarto reads output-file before running ipynb-filters. Preprocess copies so
  # nbdev's module URLs (core.html, etc.) survive without rewriting notebooks.
  site=$(mktemp -d "$RUNNER_TEMP/nbdev-site.XXXXXXXX")
  cp _quarto.yml "$site/"
  for asset in sidebar.yml custom.yml styles.css; do
    if [[ -f "$asset" ]]; then cp "$asset" "$site/"; fi
  done
  for notebook in *.ipynb; do
    nbdev_filter < "$notebook" > "$site/$notebook"
  done
  (cd "$site" && quarto render --no-execute)
  test -s "$site/_docs/index.html"
  echo "docs-directory=$site/_docs" >> "$GITHUB_OUTPUT"
fi
