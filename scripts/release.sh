#!/usr/bin/env bash
# Builds the release candidate from a commit, never from the working directory: dist/dte-<version>.tar.gz + .sha256,
# then installs that very file in a throwaway HOME and runs it. Publishes nothing.   usage: scripts/release.sh [commit]
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD target=x86_64-unknown-linux-musl
sha=$(git rev-parse --verify "${1:-HEAD}^{commit}")
version=$(git show "$sha:dte/__init__.py" | sed -n 's/^__version__ = "\(.*\)"$/\1/p')
[ -n "$version" ]
name=dte-$version; mkdir -p dist
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/source" "$tmp/out" "$tmp/home"
git archive "$sha" | tar x -C "$tmp/source"
# the binary comes from the same commit; paths of this machine are left out of it
(cd "$tmp/source/rust" && CARGO_TARGET_DIR="$root/rust/target/package" \
  RUSTFLAGS="--remap-path-prefix=$tmp/source=dte --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=cargo" \
  cargo build -q --release --locked -p dte-tui --target $target)
git archive --format=tar --prefix="$name/" "$sha" -- dte install.sh pyproject.toml README.md README.pt-BR.md CODE_OF_CONDUCT.md SUPPORT.md CHANGELOG.md LICENSE NOTICE SECURITY.md \
  CONTRIBUTING.md docs/README.md docs/guide docs/assets | tar x -C "$tmp/out"
mkdir "$tmp/out/$name/bin"
install -m755 "rust/target/package/$target/release/dte-tui" "$tmp/out/$name/bin/dte-tui"
python3 "$tmp/source/scripts/third_party.py" "$tmp/source/rust" > "$tmp/out/$name/bin/THIRD-PARTY-LICENSES.txt"
! grep -aqF "$HOME" "$tmp/out/$name/bin/dte-tui" || { echo "the binary names this machine's home directory" >&2; exit 1; }
tar -C "$tmp/out" --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$(git show -s --format=%ct "$sha")" -cf - "$name" | gzip -n > "dist/$name.tar.gz"
(cd dist && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256" && sha256sum -c "$name.tar.gz.sha256")

tar xzf "dist/$name.tar.gz" -C "$tmp"
run() { env -u PYTHONPATH HOME="$tmp/home" XDG_STATE_HOME="$tmp/home/state" "$@"; }
run "$tmp/$name/install.sh" >/dev/null
rm -rf "${tmp:?}/$name"                                    # the installed copy must stand alone
git init -q "$tmp/repo"; git -C "$tmp/repo" -c user.name=x -c user.email=x@x commit -q --allow-empty -m base
[ "$(run "$tmp/home/.local/bin/dte" --version)" = "dte $version" ]
(cd "$tmp/repo" && run "$tmp/home/.local/bin/dte" init >/dev/null && run "$tmp/home/.local/bin/dte" status >/dev/null)
run "$tmp/home/.local/share/dte/lib/bin/dte-tui" --demo --once | grep -q "DEMO: simulated data"
run bash -c '"$HOME/.local/bin/dte" adaptive --help >/dev/null'
echo "$name from $sha: built, installed and started in a throwaway HOME"
