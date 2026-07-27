#!/usr/bin/env bash
#
# install.sh — drop this workflow into whichever agent you use.
#
#   ./tools/install.sh claude              -> ~/.claude/skills/seoaudit
#   ./tools/install.sh codex   [dir]       -> <dir>/AGENTS.md + <dir>/.seo-audit
#   ./tools/install.sh cursor  [dir]       -> <dir>/.cursor/rules/seo-audit.mdc
#   ./tools/install.sh copilot [dir]       -> <dir>/.github/instructions/
#   ./tools/install.sh gemini  [dir]       -> <dir>/GEMINI.md
#
# `dir` defaults to the current directory. Nothing is overwritten without a
# prompt, because clobbering somebody's existing AGENTS.md would be rude.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_AGENT="${1:-}"
DEST="${2:-$PWD}"

die()  { echo "error: $*" >&2; exit 1; }
info() { echo "  $*"; }

confirm_overwrite() {
  [[ -e "$1" ]] || return 0
  read -rp "  $1 exists. Overwrite? [y/N] " reply
  [[ "$reply" =~ ^[Yy]$ ]] || return 1
}

copy_engine() {
  # The scripts are the part every agent needs regardless of instruction format.
  local into="$1"
  mkdir -p "$into"
  cp -R "$REPO/skill/scripts" "$REPO/skill/references" "$into/"
  info "scripts + references -> $into"
}

[[ -n "$TARGET_AGENT" ]] || die "usage: install.sh <claude|codex|cursor|copilot|gemini> [dir]"

# Make sure generated files are current before installing any of them.
if [[ "$TARGET_AGENT" != "claude" ]]; then
  python3 "$REPO/tools/build.py" >/dev/null || die "build.py failed"
fi

case "$TARGET_AGENT" in
  claude)
    SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
    OUT="$SKILLS_DIR/seoaudit"
    confirm_overwrite "$OUT" || die "aborted"
    mkdir -p "$SKILLS_DIR"
    rm -rf "$OUT"
    cp -R "$REPO/skill" "$OUT"
    info "installed -> $OUT"
    echo
    echo "Restart Claude Code, then run: /seoaudit example.com"
    ;;

  codex)
    confirm_overwrite "$DEST/AGENTS.md" || die "aborted"
    cp "$REPO/AGENTS.md" "$DEST/AGENTS.md"
    copy_engine "$DEST/.seo-audit"
    # AGENTS.md points at skill/scripts; inside a host repo they live elsewhere.
    if sed --version >/dev/null 2>&1; then
      sed -i 's|skill/scripts/|.seo-audit/scripts/|g; s|skill/references/|.seo-audit/references/|g' "$DEST/AGENTS.md"
    else
      sed -i '' 's|skill/scripts/|.seo-audit/scripts/|g; s|skill/references/|.seo-audit/references/|g' "$DEST/AGENTS.md"
    fi
    info "AGENTS.md -> $DEST/AGENTS.md"
    echo
    echo "If you already had an AGENTS.md, merge the two by hand — Codex reads one file."
    ;;

  cursor)
    mkdir -p "$DEST/.cursor/rules"
    confirm_overwrite "$DEST/.cursor/rules/seo-audit.mdc" || die "aborted"
    cp "$REPO/dist/cursor/seo-audit.mdc" "$DEST/.cursor/rules/seo-audit.mdc"
    copy_engine "$DEST/.seo-audit"
    info "rule -> $DEST/.cursor/rules/seo-audit.mdc"
    ;;

  copilot)
    mkdir -p "$DEST/.github/instructions"
    confirm_overwrite "$DEST/.github/instructions/seo-audit.instructions.md" || die "aborted"
    cp "$REPO/dist/copilot/seo-audit.instructions.md" \
       "$DEST/.github/instructions/seo-audit.instructions.md"
    copy_engine "$DEST/.seo-audit"
    info "instructions -> $DEST/.github/instructions/"
    ;;

  gemini)
    confirm_overwrite "$DEST/GEMINI.md" || die "aborted"
    cp "$REPO/dist/gemini/GEMINI.md" "$DEST/GEMINI.md"
    copy_engine "$DEST/.seo-audit"
    info "GEMINI.md -> $DEST/GEMINI.md"
    ;;

  *)
    die "unknown agent '$TARGET_AGENT'. Expected: claude, codex, cursor, copilot, gemini"
    ;;
esac

echo
echo "Next: set up a credential."
echo "  export GSC_ACCESS_TOKEN=...                        (quickest)"
echo "  python3 .../gsc_client.py --credentials sa.json    (service account)"
echo "  python3 .../gsc_client.py --oauth-client cs.json   (interactive)"
echo "See README.md for how to obtain each."
