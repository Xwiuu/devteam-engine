#!/usr/bin/env bash
# Integration scenarios in throwaway containers, one per part and all at once: no network, no credential, no model.
# usage: tests/integration/run.sh [part...]     parts are listed at the end of scenarios.py
here=$(cd "$(dirname "$0")/../.." && pwd)
podman build -q -t dte-s03 -f "$here/lab/Containerfile.s03" "$here/lab" >/dev/null || exit 1
target=x86_64-unknown-linux-musl; screen=$here/rust/target/$target/release/dte-tui          # static: runs in any container
(cd "$here/rust" && cargo build -q --release -p dte-tui --target $target) || exit 1
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
one() {
  c=dte-it-${TAG:-}$1
  podman rm -f "$c" >/dev/null 2>&1
  # only so bubblewrap can mount a fresh /proc inside this throwaway container (not needed on a host): the SELinux
  # type for nested engines (still enforcing) and unmasked /proc. No privilege is added. That type may not execute
  # podman-init, so no --init (zombies are already treated as dead).
  podman run -d --name "$c" --network none --memory 3g --security-opt label=type:container_engine_t --security-opt 'unmask=/proc/*' dte-s03 >/dev/null || return 1
  podman exec "$c" mkdir -p /home/lab/dte/bin && podman cp "$here/dte" "$c:/home/lab/dte/dte" && podman cp "$here/tests" "$c:/home/lab/dte/tests" \
    && podman cp "$screen" "$c:/home/lab/dte/bin/dte-tui" || return 1
  [ "${REAL_RESERVE:-0}" = 1 ] || podman cp "$here/tests/integration/sitecustomize.py" "$c:/home/lab/dte/sitecustomize.py"
  podman exec "$c" bash -c "git config --global user.name lab; git config --global user.email lab@localhost; git config --global init.defaultBranch main; timeout 900 python3 /home/lab/dte/tests/integration/scenarios.py $1"; rc=$?
  [ "${KEEP:-0}" = 1 ] || podman rm -f -t 0 "$c" >/dev/null
  return $rc
}
[ $# -gt 0 ] || set -- 1 2 3 4 5 6 7 8
for part in "$@"; do (one "$part" >"$out/$part.log" 2>&1; echo $? >"$out/$part.rc") & done
wait
rc=0
for part in "$@"; do echo "== part $part"; cat "$out/$part.log"; [ "$(cat "$out/$part.rc")" = 0 ] || rc=1; done
echo "PASS $(cat "$out"/*.log | grep -c '^PASS') FAIL $(cat "$out"/*.log | grep -c '^FAIL')"
exit $rc
