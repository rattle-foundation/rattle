#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# soak.sh SERVER LOAD OUT [TIME]: the long run of a server under load (issue #73), Linux only.
#
# SERVER is a program that takes its address as its argument and ends with status 0 on SIGTERM (the guide's app), LOAD is the program of
# stack/load, OUT a new folder for the results, TIME how long (8h). The server gets two processors, the load
# two others. Two loads run beside each other: `load soak` on kept connections, which judges the run (memory,
# open files, failures), and one that opens a new connection for each request. Every SOAK_INTERVAL the server's
# memory, open files, threads and processor time are written to OUT/samples.csv. At the end the server is sent
# SIGTERM, and its exit status and the time it took are written down. The status is 0 only when both loads and
# the server ended with 0.
#
#   stack/load/soak.sh out/guide out/load soak-results 8h
#
# Set SOAK_PATH (/health), SOAK_RATE (2000 a second), SOAK_NEW_RATE (100), SOAK_CPUS (0,1), SOAK_LOAD_CPUS
# (2,3), SOAK_PORT (18090), SOAK_INTERVAL (60, seconds) and SOAK_WARMUP (5m) to change the defaults.
set -euo pipefail
[ $# -ge 3 ] || { echo "usage: soak.sh SERVER LOAD OUT [TIME]" >&2; exit 2; }
server=$1 load=$2 out=$3 time=${4:-8h}
path=${SOAK_PATH:-/health} rate=${SOAK_RATE:-2000} new_rate=${SOAK_NEW_RATE:-100}
cpus=${SOAK_CPUS:-0,1} load_cpus=${SOAK_LOAD_CPUS:-2,3}
address=127.0.0.1:${SOAK_PORT:-18090}
interval=${SOAK_INTERVAL:-60} warmup=${SOAK_WARMUP:-5m}
mkdir "$out"
{
  date -u +"start %Y-%m-%dT%H:%M:%SZ"
  uname -srm
  echo "server $server on processors $cpus, load on $load_cpus, $path, $rate + $new_rate a second, $time"
  sha256sum "$server" "$load"
} > "$out/run.txt"

# A server may log each request: eight hours of that is gigabytes, so only what is not "info" is kept.
taskset -c "$cpus" "$server" "$address" > "$out/server.out" 2> >(grep --line-buffered -v '"level":"info"' > "$out/server.err" || true) &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
for _ in $(seq 100); do
  (exec 3<> "/dev/tcp/${address%:*}/${address#*:}") 2>/dev/null && break
  sleep 0.1
done
kill -0 "$pid"

sample() {
  local began=$SECONDS memory threads ticks
  echo "seconds,rss_kb,peak_rss_kb,open_files,threads,cpu_ticks"
  while [ -r "/proc/$pid/status" ]; do
    memory=$(awk '/^VmRSS/{r=$2} /^VmHWM/{h=$2} END{printf "%s,%s", r, h}' "/proc/$pid/status" 2>/dev/null) || break
    threads=$(awk '/^Threads/{print $2}' "/proc/$pid/status" 2>/dev/null) || break
    ticks=$(awk '{print $14 + $15}' "/proc/$pid/stat" 2>/dev/null) || break
    echo "$((SECONDS - began)),$memory,$(ls "/proc/$pid/fd" 2>/dev/null | wc -l),$threads,$ticks"
    sleep "$interval"
  done
}
sample > "$out/samples.csv" &
sampler=$!

taskset -c "$load_cpus" "$load" "http://$address$path" -c 8 -r "$new_rate" -d "$time" --new-connections > "$out/new-connections.txt" 2>&1 &
fresh=$!
status=0
taskset -c "$load_cpus" "$load" soak "http://$address$path" --pid "$pid" -c 16 -r "$rate" -d "$time" \
  --interval "${interval}s" --warmup "$warmup" > "$out/soak.txt" 2>&1 || status=$?
fresh_status=0
wait "$fresh" || fresh_status=$?
kill "$sampler" 2>/dev/null || true

began=$(date +%s%N)
kill -TERM "$pid"
server_status=0
wait "$pid" || server_status=$?
trap - EXIT
{
  date -u +"end %Y-%m-%dT%H:%M:%SZ"
  echo "load soak exit $status"
  echo "new-connections exit $fresh_status"
  echo "server exit $server_status after SIGTERM in $((($(date +%s%N) - began) / 1000000)) ms"
  awk -F, 'NR==2{for(i=2;i<=5;i++)a[i]=$i} NR>1{for(i=2;i<=5;i++){z[i]=$i; if($i+0>m[i])m[i]=$i}}
    END{split("rss_kb peak_rss_kb open_files threads",n," "); for(i=2;i<=5;i++) print n[i-1]": first "a[i]", last "z[i]", highest "m[i]}' "$out/samples.csv"
} >> "$out/run.txt"
cat "$out/run.txt"
[ "$status" = 0 ] && [ "$fresh_status" = 0 ] && [ "$server_status" = 0 ]
