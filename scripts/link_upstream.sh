#!/bin/sh
# Link <git root>/.agentic/upstream to the pinned tree and the curated herdr-core skill
# into every harness skill root. Usage: link_upstream.sh <absolute target folder>
# Never copies, never removes, writes only under <root>. Exits 0 on every
# skip so a consumer shellHook under `set -e` still starts.

warn() { printf 'agentic-config: %s\n' "$*" >&2; }

case "$1" in
  /*) [ "$#" -eq 1 ] && [ -d "$1" ] || { echo "usage: link_upstream.sh <absolute target folder>" >&2; exit 2; } ;;
  *) echo "usage: link_upstream.sh <absolute target folder>" >&2; exit 2 ;;
esac
target=$1

root=$(git rev-parse --show-toplevel 2>/dev/null) || {
  warn "not in a git repository (or git is missing); upstream link skipped" || :
  exit 0
}

# Link the pinned tree into <root>/.agentic/upstream. Always returns 0.
link_upstream_tree() {
  link="$root/.agentic/upstream"
  if [ -L "$link" ]; then
    if [ "$(readlink "$link")" = "$target" ]; then
      return 0
    fi
  elif [ -e "$link" ]; then
    warn "$link exists and is not a link; move it away to let the shell link the pinned tree" || :
    return 0
  fi

  if [ -L "$root/.agentic" ]; then
    warn "$root/.agentic is a link; upstream link skipped" || :
    return 0
  fi

  if mkdir -p "$root/.agentic" 2>/dev/null && ln -sfn "$target" "$link" 2>/dev/null; then
    return 0
  fi
  warn "could not link $link; upstream link skipped" || :
  return 0
}

# Link one curated skill folder into a harness skill root. Always returns 0.
link_skill() {
  src="$1"         # $target/.rulesync/skills/.curated/herdr-core (store path)
  skill_root="$2"  # $root/.claude/skills | $root/.agents/skills | $root/.opencode/skills
  harness_dir=$(dirname "$skill_root")
  dst="$skill_root/herdr-core"

  # Idempotent: an already-correct link is left untouched (inode and mtime stable).
  if [ "$(readlink "$dst" 2>/dev/null)" = "$src" ]; then
    return 0
  fi
  # Never follow a symlinked harness dir or skills dir out of the git root.
  if [ -L "$harness_dir" ] || [ -L "$skill_root" ]; then
    warn "$harness_dir or $skill_root is a link; skill link skipped" || :
    return 0
  fi
  # A consumer-owned real folder or file wins: warn and skip.
  if [ -e "$dst" ] && [ ! -L "$dst" ]; then
    warn "$dst exists and is not a link; leaving the consumer skill" || :
    return 0
  fi
  # A symlink to another target or a dangling symlink is refreshed by ln -sfn.
  if mkdir -p "$skill_root" 2>/dev/null && ln -sfn "$src" "$dst" 2>/dev/null; then
    return 0
  fi
  warn "could not link $dst; skill link skipped" || :
  return 0
}

link_upstream_tree || :
src="$target/.rulesync/skills/.curated/herdr-core"
link_skill "$src" "$root/.claude/skills" || :
link_skill "$src" "$root/.agents/skills" || :
link_skill "$src" "$root/.opencode/skills" || :
exit 0
