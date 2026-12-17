#!/usr/bin/env bash
# Offline regression: parsing, argument validation, and 50 simultaneous jobs.
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
work=$(mktemp -d)
runner=''
cleanup() {
    if [[ -n $runner ]]; then kill -TERM "$runner" 2>/dev/null || true; wait "$runner" 2>/dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
printf 'UE1 100.100.100.1 duplicate 100.100.100.1\nUE2 10.0.0.2\n0.0.0.0 127.0.0.1 224.1.1.1 169.254.1.1 255.255.255.255 999.1.1.1 01.1.1.1\n' > "$work/ues.text"
bash "$script_dir/ping_ues.sh" "$work/ues.text" --dry-run > "$work/preview"
grep -q 'Loaded 2 unique UE IPs' "$work/preview"
grep -q -- '-c 10 100.100.100.1' "$work/preview"
if bash "$script_dir/ping_ues.sh" "$work/ues.text" -s '56;whoami' --dry-run >/dev/null 2>&1; then
    echo 'Invalid size accepted' >&2; exit 1
fi
mkdir "$work/bin" "$work/started"
cat > "$work/bin/ping" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" > "$TEST_WORK/started/${!#}"
while [[ ! -f $TEST_WORK/release ]]; do sleep 0.05; done
exit 0
EOF
chmod +x "$work/bin/ping"
awk 'BEGIN { for(i=1;i<=50;i++) print "100.100.100." i }' > "$work/fifty.text"
export TEST_WORK="$work"
PATH="$work/bin:$PATH" bash "$script_dir/ping_ues.sh" "$work/fifty.text" -c 0 -o "$work/logs" > "$work/run.log" &
runner=$!
started=0
for ((attempt=0;attempt<200;attempt++)); do
    files=("$work/started/"*)
    if [[ -e ${files[0]} && ${#files[@]} -eq 50 ]]; then started=1; break; fi
    sleep 0.05
done
((started)) || { echo 'Not all 50 targets started before earlier pings finished' >&2; exit 1; }
touch "$work/release"
wait "$runner"
runner=''
grep -q 'Finished: 50 targets, 0 with nonzero exit status' "$work/run.log"
printf 'PASS: parsing, invalid arguments, and 50 concurrent targets (mock ping only)\n'

# Model one-second ping windows; all UEs must restart after a one-second pause.
cat > "$work/bin/ping" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*"
sleep 1
exit "${MOCK_EXIT_CODE:-0}"
EOF
before=$SECONDS
PATH="$work/bin:$PATH" bash "$script_dir/ping_ues.sh" "$work/ues.text" \
    --on 1 --pause 1 --cycles 2 -o "$work/cycles" > "$work/cycles.log"
((SECONDS - before >= 3)) || { echo 'Cycle pause was skipped' >&2; exit 1; }
for cycle in 1 2; do
    for ip in 100.100.100.1 10.0.0.2; do
        grep -q -- '-w 1' "$work/cycles/cycle-$cycle/$ip.log"
        if grep -q -- '-c ' "$work/cycles/cycle-$cycle/$ip.log"; then
            echo 'Timed cycle unexpectedly limited probe count' >&2; exit 1
        fi
    done
done
grep -q 'Completed 2 cycle(s)' "$work/cycles.log"
[[ $(grep -c 'Pausing' "$work/cycles.log") -eq 1 ]]
if PATH="$work/bin:$PATH" MOCK_EXIT_CODE=1 bash "$script_dir/ping_ues.sh" "$work/ues.text" \
    --on 1 --cycles 2 -o "$work/failures" > "$work/failures.log"; then
    echo 'Failed pings incorrectly returned success' >&2; exit 1
fi
grep -q 'Completed 2 cycle(s)' "$work/failures.log"
if bash "$script_dir/ping_ues.sh" "$work/ues.text" --on 1 -c 10 --dry-run >/dev/null 2>&1; then
    echo 'Conflicting count accepted' >&2; exit 1
fi
printf 'PASS: timed cycles, pause, per-cycle logs, and continuing after ping failures\n'
