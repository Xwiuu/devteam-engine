#!/usr/bin/env bash
# The whole unit suite over JOBS low-priority processes (default: one per CPU, at most 8). Slow files go first, split in shards;
# every test runs exactly once. Fails if any part fails. SLOW=1 lists the parts that took longest.   usage: tests/run.sh [file...]
cd "$(dirname "$0")/.." || exit 1
cpus=$(nproc); [ "$cpus" -gt 8 ] && cpus=8
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
export out
slow="tests/test_bench07_final_gate.py tests/test_bench08_answers.py tests/test_bench05_fixes.py tests/test_s11_mission.py tests/test_s12_research.py tests/test_s11_recovery.py tests/test_s16_planning.py
tests/test_s19_gates.py tests/test_s20_recovery.py tests/test_s17_modes.py tests/test_s18_cost.py tests/test_s21_review.py
tests/test_s10_release.py tests/test_s08_quality.py tests/test_s13_remote.py tests/test_s09r1_network.py tests/test_s36_home.py tests/test_s37_guide.py"
[ $# -gt 0 ] || set -- tests/test_*.py
parts() {
  for i in 0 1 2 3 4 5 6 7; do for f in $slow; do case " $* " in *" $f "*) echo "$f $i/8";; esac; done; done
  for f in "$@"; do case " ${slow//$'\n'/ } " in *" $f "*) ;; *) echo "$f 0/1";; esac; done
}
parts "$@" | xargs -P "${JOBS:-$cpus}" -L1 sh -c \
  'log="$out/$(basename "$1").${2%/*}"; DTE_SHARD=$2 nice -n 10 python3 -m pytest -q -p no:cacheprovider "$1" >"$log.log" 2>&1
   rc=$?; [ $rc = 0 ] || [ $rc = 5 ] || touch "$log.failed"' _
if ls "$out"/*.failed >/dev/null 2>&1; then
  for f in "$out"/*.failed; do cat "${f%.failed}.log"; done
  rc=1
fi
cat "$out"/*.log | awk '/ (passed|failed|skipped|error)/ && / in [0-9.]+s/ {for (i = 1; i < NF; i++) if ($i ~ /^[0-9]+$/) n[$(i+1)] += $i}
  END {for (k in n) {w = k; sub(",", "", w); t[w] += n[k]}; for (w in t) printf "%s %d  ", w, t[w]; print ""}'
[ -z "${SLOW:-}" ] || grep -HoE "in [0-9.]+s" "$out"/*.log | sed 's|.*/||; s|.log:in | |' | sort -k2 -rn | head -20
exit "${rc:-0}"
