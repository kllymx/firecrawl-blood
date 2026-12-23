#!/bin/bash
set -euo pipefail
if [[ $# != 2 || ! -x $1 || ! -x $2 || $1 != /* || $2 != /* ]]; then
  echo "Usage: bash bench/speed.sh /path/to/fcb /path/to/firecrawl-local" >&2
  exit 1
fi
cd "$(dirname "$0")"
export FIRECRAWL_CLOUD=off FIRECRAWL_LOCAL_BROWSER=never
unset FIRECRAWL_API_KEY FIRECRAWL_API_URL ORIGIN ONLY PLAIN
mkdir -p out
[[ -f corpus/index.json ]] || python3 corpus.py
children=()
cleanup() {
  for pid in "${children[@]}"; do
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT
trap 'exit 130' INT TERM
wait_for() {
  for i in {1..60}; do
    kill -0 "$1" 2>/dev/null || return 1
    if curl --noproxy '*' --max-time 1 -s -o /dev/null "http://127.0.0.1:$2/"; then
      kill -0 "$1"
      return
    fi
    sleep 1
  done
  echo "Server on port $2 did not start" >&2
  return 1
}
bun origin.ts corpus 8900 &
children+=("$!")
wait_for "${children[0]}" 8900
python3 crawlbench.py "$1" "$2" --rounds "${ROUNDS:-9}"

rss() { ps -o rss= -p "$1" | awk '{printf "%.1f MiB", $1/1024}'; }
memory() { echo "$1 rss fcb $(rss "${children[1]}") local $(rss "${children[2]}")"; }
"$1" serve --port 3911 --allow-private &
children+=("$!")
"$2" serve --port 3912 --allow-private --browser never &
children+=("$!")
sleep 1.5
wait_for "${children[1]}" 3911
wait_for "${children[2]}" 3912
{
  memory idle
  for port in 3911 3912; do bun load.ts "$port" 16 500 >/dev/null; done
  for round in {1..5}; do
    for concurrency in 16 64; do
      for port in 3911 3912; do bun load.ts "$port" "$concurrency"; done
    done
  done
  memory "after load"
} | tee out/serve.txt
