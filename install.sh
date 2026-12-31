#!/usr/bin/env bash
# Installs DTE for this user: a copy under ~/.local/share/dte and the command ~/.local/bin/dte. No root, no network,
# nothing in the system's Python. `--uninstall` removes both and keeps the projects' state (~/.local/state/dte).
# `--prefix DIR` installs under DIR instead of ~/.local: two versions can live side by side.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
prefix="$HOME/.local"
if [ "${1:-}" = --prefix ]; then
  [ -n "${2:-}" ] || { echo "--prefix needs a directory" >&2; exit 2; }
  mkdir -p "$2"; prefix=$(cd "$2" && pwd); shift 2
fi
share="$prefix/share/dte" command="$prefix/bin/dte" mark="# written by the DTE installer"

if [ -e "$command" ] && ! grep -qF "$mark" "$command"; then
  echo "$command exists and is not from this installer: move it first" >&2; exit 1
fi
if [ "${1:-}" = --uninstall ]; then
  [ -e "$command" ] || [ -e "$share/lib/dte/cli.py" ] || { echo "nothing installed under $prefix" >&2; exit 1; }
  rm -rf "$share/lib" "$share"/new.* "$command"
  rmdir "$share" 2>/dev/null || true
  echo "removed; the state of your projects stays in ${XDG_STATE_HOME:-$HOME/.local/state}/dte"; exit 0
fi
[ $# = 0 ] || { echo "usage: install.sh [--prefix DIR] [--uninstall]" >&2; exit 2; }
/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Python 3.11 or newer is needed at /usr/bin/python3" >&2; exit 1; }

mkdir -p "$share" "$(dirname "$command")"
new=$(mktemp -d "$share/new.XXXXXX"); trap 'rm -rf "$new"' EXIT
cp "$here"/dte/*.py "$new/"
screen=
for built in "$here/bin/dte-tui" "$here"/rust/target/{x86_64-unknown-linux-musl/,}release/dte-tui; do
  if [ -z "$screen" ] && [ -x "$built" ] && "$built" --version >/dev/null 2>&1; then screen=$built; fi
done
mkdir -p "$share/lib/bin"
if [ -n "$screen" ]; then
  cp "$screen" "$share/lib/bin/dte-tui.new"; chmod 755 "$share/lib/bin/dte-tui.new"; mv "$share/lib/bin/dte-tui.new" "$share/lib/bin/dte-tui"
else
  rm -f "$share/lib/bin/dte-tui"
fi
# the working copy is touched last: a failure above leaves the installed version as it was
rm -rf "$share/lib/dte.old"; mkdir -p "$share/lib"
[ ! -e "$share/lib/dte" ] || mv "$share/lib/dte" "$share/lib/dte.old"
chmod 755 "$new"; mv "$new" "$share/lib/dte"; rm -rf "$share/lib/dte.old"
printf '#!/bin/sh\n%s\nPYTHONPATH="%s" exec /usr/bin/python3 -P -m dte "$@"\n' "$mark" "$share/lib" > "$command"
chmod 755 "$command"

"$command" --version
missing=
for tool in git bwrap herdr claude; do command -v "$tool" >/dev/null || missing="$missing $tool"; done
[ -z "$missing" ] || echo "still needed on PATH:$missing (see README.md)"
[ -n "$screen" ] || echo "without the Command Center (dte tui): run cargo build --release in rust/ and install again"
case ":$PATH:" in *":$prefix/bin:"*) ;; *) echo "add $prefix/bin to PATH" ;; esac
echo "next: dte login, then dte doctor"
