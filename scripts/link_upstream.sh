#!/bin/sh
# Link <git root>/.agentic/upstream to the pinned agentic-config tree.
# Usage: link_upstream.sh <absolute target folder>
# Never copies, never removes, writes only under <root>/.agentic/. Exits 0 on every
# skip so a consumer shellHook under `set -e` still starts.

warn() { printf 'agentic-config: %s\n' "$*" >&2; }

case "$1" in
  /*) [ "$#" -eq 1 ] && [ -d "$1" ] || { echo "usage: link_upstream.sh <absolute target folder>" >&2; exit 2; } ;;
  *) echo "usage: link_upstream.sh <absolute target folder>" >&2; exit 2 ;;
esac
target=$1

root=$(git rev-parse --show-toplevel 2>/dev/null) || {
  warn "not in a git repository (or git is missing); upstream link skipped"
  exit 0
}
link="$root/.agentic/upstream"

if [ -L "$link" ]; then
  [ "$(readlink "$link")" = "$target" ] && exit 0
elif [ -e "$link" ]; then
  warn "$link exists and is not a link; move it away to let the shell link the pinned tree"
  exit 0
fi

if [ -L "$root/.agentic" ]; then
  warn "$root/.agentic is a link; upstream link skipped"
  exit 0
fi

if mkdir -p "$root/.agentic" 2>/dev/null && ln -sfn "$target" "$link" 2>/dev/null; then
  exit 0
fi
warn "could not link $link; upstream link skipped"
exit 0
