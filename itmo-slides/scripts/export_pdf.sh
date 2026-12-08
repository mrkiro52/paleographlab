#!/bin/sh
# Usage: export_pdf.sh deck.pptx [deck.pdf]
# Uses Microsoft PowerPoint on macOS, otherwise LibreOffice (soffice).
set -e
in="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
out="${2:-${in%.*}.pdf}"
out="$(cd "$(dirname "$out")" && pwd)/$(basename "$out")"

if [ "$(uname)" = Darwin ] && [ -d "/Applications/Microsoft PowerPoint.app" ]; then
  # PowerPoint is sandboxed: it may write only to folders the user granted once.
  # A fixed staging folder means a single "Grant access" click, ever.
  box="${ITMO_SLIDES_EXPORT_DIR:-$HOME/Documents/itmo-lab-slides-export}"
  mkdir -p "$box"
  name="$(basename "${in%.*}")"
  cp "$in" "$box/$name.pptx"
  rm -f "$box/$name.pdf"
  osascript - "$box/$name.pptx" "$box/$name.pdf" <<'EOF'
on run argv
  set inPath to POSIX file (item 1 of argv)
  set outPath to item 2 of argv
  with timeout of 300 seconds
    tell application "Microsoft PowerPoint"
      open inPath
      set pres to active presentation
      save pres in POSIX file outPath as save as PDF
      close pres saving no
    end tell
  end timeout
end run
EOF
  mv "$box/$name.pdf" "$out"
  rm -f "$box/$name.pptx"
elif command -v soffice >/dev/null; then
  tmp="$(mktemp -d)"
  soffice --headless --convert-to pdf --outdir "$tmp" "$in" >/dev/null
  mv "$tmp/$(basename "${in%.*}").pdf" "$out"
  rmdir "$tmp"
else
  echo "Need Microsoft PowerPoint (macOS) or LibreOffice: brew install --cask libreoffice" >&2
  exit 1
fi
echo "$out"
