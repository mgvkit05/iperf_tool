#!/usr/bin/env bash
# Linux server: one concurrent iputils ping process per unique UE IPv4 address.
set -euo pipefail
export LC_ALL=C

usage() {
    cat <<'EOF'
Usage: bash ping_ues.sh UE_FILE [options]
  -i SECONDS   Interval between probes (default: 1)
  -s BYTES     ICMP payload bytes, 0-65507 (default: 56)
  -c COUNT     Probes per UE; 0 means unlimited (default: 10)
  -W SECONDS   Reply timeout (default: 2)
  -w SECONDS   Overall deadline per UE; 0 means none (default: 0)
  --on SECONDS Ping duration per cycle; implies unlimited probe count
  --pause SECONDS  Pause after each cycle, except the last (default: 0)
  --cycles N   Number of cycles; 0 repeats until Ctrl+C (default: 1)
  -t TTL       IPv4 TTL, 1-255 (default: 64)
  -o DIRECTORY Create a new directory for per-UE logs (default: unique ./ping-ues.XXXXXX)
  --dry-run    Print parsed targets and commands without sending traffic
  -h, --help   Show this help

Reads .txt, .text, or another plain-text file; scans all columns, like the GUI.
Starts ALL unique targets concurrently. Ctrl+C stops this script's ping jobs.
With count=0 and deadline=0, pings run until stopped. Requires Bash 4+, awk,
and Linux iputils ping. Short intervals may require server permissions.
EOF
}
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }
[[ ${1:-} != -h && ${1:-} != --help ]] || { usage; exit 0; }
[[ $# -ge 1 ]] || { usage >&2; exit 1; }
input=$1
shift
interval=1 size=56 count=10 timeout=2 deadline=0 ttl=64 outdir='' dry_run=0
on='' pause=0 cycles=1 count_explicit=0
while (($#)); do
    case $1 in
        -i|-s|-c|-W|-w|-t|-o|--on|--pause|--cycles)
            (($# >= 2)) || die "Missing value for $1"
            case $1 in
                -i) interval=$2 ;; -s) size=$2 ;; -c) count=$2; count_explicit=1 ;;
                -W) timeout=$2 ;; -w) deadline=$2 ;; -t) ttl=$2 ;;
                --on) on=$2 ;; --pause) pause=$2 ;; --cycles) cycles=$2 ;;
                -o) outdir=$2; [[ -n $outdir ]] || die 'Log directory cannot be empty' ;;
            esac
            shift 2 ;;
        --dry-run) dry_run=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "Unknown option: $1" ;;
    esac
done
[[ -f $input && -r $input ]] || die "Cannot read input file: $input"
command -v awk >/dev/null || die 'awk is required'
validate_integer() {
    local name=$1 value=$2 minimum=$3 maximum=$4
    [[ $value =~ ^(0|[1-9][0-9]*)$ && ${#value} -le 10 ]] || die "$name must be an integer"
    ((value >= minimum && value <= maximum)) || die "$name must be $minimum-$maximum"
}
validate_seconds() {
    local name=$1 value=$2
    [[ $value =~ ^([0-9]+([.][0-9]+)?|[.][0-9]+)$ ]] || die "$name must be a positive number"
    awk -v v="$value" 'BEGIN { exit !(v > 0 && v <= 86400) }' || die "$name must be >0 and <=86400 seconds"
}
validate_seconds Interval "$interval"
validate_seconds Timeout "$timeout"
validate_integer Size "$size" 0 65507
validate_integer Count "$count" 0 2147483647
validate_integer Deadline "$deadline" 0 2147483647
validate_integer TTL "$ttl" 1 255
validate_integer Pause "$pause" 0 2147483647
validate_integer Cycles "$cycles" 0 2147483647
if [[ -n $on ]]; then
    validate_integer On "$on" 1 2147483647
    ((count_explicit == 0 || count == 0)) || die '--on requires -c 0 or no -c option'
    ((deadline == 0 || deadline == on)) || die '--on and -w must specify the same duration'
    deadline=$on
    count=0
fi
((cycles == 1 || count > 0 || deadline > 0)) || die 'Repeated cycles need --on, -w, or a finite count'

# Validate octets and word boundaries, preserve order, and remove duplicates.
# Mirrors the GUI exclusions: unspecified, loopback, multicast, link-local,
# and limited broadcast. Private and shared UE addresses are retained.
parsed=$(awk '
function valid(ip,    a,n,i) {
    n=split(ip,a,".")
    if(n!=4) return 0
    for(i=1;i<=4;i++)
        if(a[i]>255 || (length(a[i])>1 && substr(a[i],1,1)=="0")) return 0
    return !(a[1]==127 || (a[1]>=224 && a[1]<=239) ||
             (a[1]==169 && a[2]==254) || ip=="0.0.0.0" || ip=="255.255.255.255")
}
{
    rest=$0; before=""
    while(match(rest,/[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/)) {
        ip=substr(rest,RSTART,RLENGTH)
        left=(RSTART>1 ? substr(rest,RSTART-1,1) : before)
        right=substr(rest,RSTART+RLENGTH,1)
        if(left !~ /[[:alnum:]_]/ && right !~ /[[:alnum:]_]/ && valid(ip) && !seen[ip]++) print ip
        before=substr(ip,length(ip),1)
        rest=substr(rest,RSTART+RLENGTH)
    }
}' < "$input") || die 'Failed to parse input file'
[[ -n $parsed ]] || die 'No valid UE IPv4 addresses found'
mapfile -t ips <<< "$parsed"
options=(-4 -n -i "$interval" -s "$size" -W "$timeout" -t "$ttl")
((count == 0)) || options+=(-c "$count")
((deadline == 0)) || options+=(-w "$deadline")
printf 'Loaded %d unique UE IPs\n' "${#ips[@]}"
printf 'Schedule: cycles=%s (0=forever), pause=%ss, deadline=%ss per UE\n' "$cycles" "$pause" "$deadline"
if ((dry_run)); then
    for ip in "${ips[@]}"; do printf '%q ' ping "${options[@]}" "$ip"; printf '\n'; done
    exit 0
fi
command -v ping >/dev/null || die 'Linux iputils ping is required'
if [[ -n $outdir ]]; then
    mkdir -- "$outdir" || die 'Log directory must be new and its parent must exist'
else
    outdir=$(mktemp -d ./ping-ues.XXXXXX)
fi
declare -a pids=()
stop_jobs() {
    trap '' INT TERM
    printf '\nStopping ping jobs...\n' >&2
    local pid
    while read -r pid; do kill -TERM "$pid" 2>/dev/null || true; done < <(jobs -pr)
    wait || true
    exit 130
}
trap stop_jobs INT TERM
failed=0
cycle=1
while :; do
    cycle_dir=$outdir
    if ((cycles != 1)); then
        cycle_dir="$outdir/cycle-$cycle"
        mkdir -- "$cycle_dir"
    fi
    printf '\nStarting cycle %d\n' "$cycle"
    pids=()
    for ip in "${ips[@]}"; do
        ping "${options[@]}" "$ip" > "$cycle_dir/$ip.log" 2>&1 &
        pids+=("$!")
        printf 'Started %-15s PID=%s log=%s/%s.log\n' "$ip" "$!" "$cycle_dir" "$ip"
    done
    printf 'All %d ping processes launched. Ctrl+C to stop. Logs: %s\n' "${#ips[@]}" "$cycle_dir"
    for index in "${!pids[@]}"; do
        if wait "${pids[$index]}"; then
            printf '%s finished successfully\n' "${ips[$index]}"
        else
            rc=$?
            printf '%s exited with code %d; inspect %s/%s.log\n' "${ips[$index]}" "$rc" "$cycle_dir" "${ips[$index]}"
            failed=$((failed + 1))
        fi
    done
    ((cycles == 0 || cycle < cycles)) || break
    printf 'Cycle %d complete. Pausing %s seconds...\n' "$cycle" "$pause"
    if ((pause > 0)); then
        # Background sleep lets the signal handler interrupt the pause promptly.
        sleep "$pause" &
        wait "$!"
    fi
    cycle=$((cycle + 1))
done
trap - INT TERM
printf 'Finished: %d targets, %d with nonzero exit status. Logs: %s\n' "${#ips[@]}" "$failed" "$outdir"
printf 'Completed %d cycle(s). Nonzero exits are counted across all cycles.\n' "$cycle"
((failed == 0))
