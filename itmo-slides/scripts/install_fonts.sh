#!/bin/sh
# Copies the bundled OFL fonts into the user font folder so PowerPoint/Keynote render them.
set -e
src="$(cd "$(dirname "$0")/../assets/fonts" && pwd)"
case "$(uname)" in
  Darwin) dst="$HOME/Library/Fonts" ;;
  *) dst="$HOME/.local/share/fonts" ;;
esac
mkdir -p "$dst"
cp "$src"/*.ttf "$dst"/
command -v fc-cache >/dev/null && fc-cache -f "$dst" >/dev/null || true
echo "fonts installed to $dst"
