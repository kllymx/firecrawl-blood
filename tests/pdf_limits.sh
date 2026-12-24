#!/bin/sh
# PDF limits and hygiene with stand-in pdftotext programs: time limit, output cap, failures, and
# the child's environment. Usage: sh tests/pdf_limits.sh path/to/fcb
FCB=$(realpath "${1:-./fcb}")
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d)
trap 'kill $SRV 2>/dev/null; rm -rf "$T"' EXIT
cp "$HERE/mini.pdf" "$T/mini.pdf"
printf '#!/bin/sh\nexec sleep 30\n' > "$T/sleep.sh"
printf '#!/bin/sh\nexec yes aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n' > "$T/flood.sh"
printf '#!/bin/sh\nexit 3\n' > "$T/fail.sh"
printf '#!/bin/sh\nprintf "\\f\\f"\n' > "$T/blank.sh"
printf '#!/bin/sh\nenv\necho "ARGS: $*"\necho "CPU: $(ulimit -t) MEMORY: $(ulimit -v)"\n' > "$T/env.sh"
printf '#!/bin/sh\necho $$ > %s/pid\nexec sleep 40\n' "$T" > "$T/slow.sh"
cat > "$T/srv.py" <<'PY'
import gzip, http.server, os, sys
os.chdir(sys.argv[1]); pdf = open("mini.pdf", "rb").read()
P = {"/mini.pdf": ("application/pdf", pdf, 0), "/gz.pdf": ("application/pdf", gzip.compress(pdf), 1), "/gz.bin": ("application/octet-stream", gzip.compress(pdf), 1),
     "/about.html": ("text/html", b"<main><p>Files begin with %PDF-1.7 bytes</p></main>", 0), "/bom": ("application/octet-stream", b"\xef\xbb\xbf\n" + pdf, 0)}
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(s):
        t, b, z = P[s.path.replace("refused", "mini")]; s.send_response(403 if "refused" in s.path else 200); s.send_header("Content-Type", t); s.send_header("Content-Length", str(len(b)))
        if z: s.send_header("Content-Encoding", "gzip")
        s.end_headers(); s.wfile.write(b)
w = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); print("port", w.server_address[1], flush=True); w.serve_forever()
PY
chmod +x "$T"/*.sh
python3 "$T/srv.py" "$T" > "$T/srv.log" 2>&1 &
SRV=$!
for i in 1 2 3 4 5 6 7 8 9 10; do PORT=$(sed -n 's/.*port \([0-9]*\).*/\1/p' "$T/srv.log" | head -1); [ -n "$PORT" ] && break; sleep 0.3; done
URL="http://127.0.0.1:$PORT/mini.pdf"
pass=0; fail=0
check() { if [ "$2" = ok ]; then pass=$((pass+1)); echo "  ok    $1"; else fail=$((fail+1)); echo "  FAIL  $1  ($3)"; fi; }
run() { FIRECRAWL_CLOUD=off "$FCB" scrape "${1:-$URL}" --markdown 2>&1; }

out=$(FCB_PDFTOTEXT=/usr/bin/pdftotext run); echo "$out" | grep -q "Antwerpen (Belgium)" && check "the real pdftotext reads the sample" ok || check "the real pdftotext reads the sample" bad "$out"
s=$(date +%s); out=$(FCB_PDFTOTEXT="$T/sleep.sh" FCB_PDF_TIMEOUT=2 run); e=$(date +%s)
echo "$out" | grep -q "took more than 2s" && [ $((e-s)) -le 6 ] && check "a hung pdftotext is stopped at the time limit" ok || check "a hung pdftotext is stopped at the time limit" bad "$out in $((e-s))s"
out=$(FCB_PDFTOTEXT="$T/flood.sh" FCB_PDF_MAX_TEXT=200000 run); echo "$out" | grep -q "larger than 200000 bytes" && check "text beyond the cap is cut off" ok || check "text beyond the cap is cut off" bad "$out"
out=$(FCB_PDFTOTEXT="$T/fail.sh" run); echo "$out" | grep -q "exit 3" && check "a failing pdftotext is reported" ok || check "a failing pdftotext is reported" bad "$out"
out=$(FCB_PDFTOTEXT="$T/blank.sh" run); echo "$out" | grep -q "no text in it" && check "a PDF without text is an error, not an empty page" ok || check "a PDF without text is an error, not an empty page" bad "$out"
out=$(FCB_PDFTOTEXT=/nonexistent/pdftotext run); echo "$out" | grep -q "does not exist" && check "a wrong FCB_PDFTOTEXT is reported" ok || check "a wrong FCB_PDFTOTEXT is reported" bad "$out"
out=$(FIRECRAWL_API_KEY=fc-secret-123 ANTHROPIC_API_KEY=sk-hidden FCB_PDFTOTEXT="$T/env.sh" run)
echo "$out" | grep -q "secret-123\|sk-hidden" && check "the child does not see the caller's secrets" bad "$out" || check "the child does not see the caller's secrets" ok
echo "$out" | grep -q "^PATH=/usr/bin:/bin" && check "the child gets a minimal environment" ok || check "the child gets a minimal environment" bad "$out"
echo "$out" | grep -q "ARGS: -layout -enc UTF-8 -q - -" && check "arguments are passed as a vector (no shell)" ok || check "arguments are passed as a vector (no shell)" bad "$out"
echo "$out" | grep -q "CPU: [0-9]* MEMORY: " && check "the child's CPU time is limited" ok || check "the child's CPU time is limited" bad "$out"
B="http://127.0.0.1:$PORT"
for p in gz.pdf gz.bin bom; do out=$(run "$B/$p"); echo "$out" | grep -q "Antwerpen (Belgium)" && check "a PDF served as $p is read" ok || check "a PDF served as $p is read" bad "$out"; done
out=$(run "$B/about.html"); echo "$out" | grep -q "Files begin with" && check "a web page that mentions %PDF- is still a web page" ok || check "a web page that mentions %PDF- is still a web page" bad "$out"
for sig in HUP TERM KILL; do
  rm -f "$T/pid"; FIRECRAWL_CLOUD=off TMPDIR="$T" FCB_PDFTOTEXT="$T/slow.sh" "$FCB" scrape "$URL" > /dev/null 2>&1 & F=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do [ -s "$T/pid" ] && break; sleep 0.2; done
  kill -$sig $F; wait $F 2>/dev/null; sleep 1
  if [ -s "$T/pid" ] && ! kill -0 "$(cat "$T/pid")" 2>/dev/null; then check "SIG$sig leaves no pdftotext" ok; else check "SIG$sig leaves no pdftotext" bad "pid $(cat "$T/pid")"; kill -9 "$(cat "$T/pid")" 2>/dev/null; fi
done
cd "$T" && ln -s /usr/bin/pdftotext rel && out=$(FCB_PDFTOTEXT=rel run); echo "$out" | grep -q "Antwerpen" && check "FCB_PDFTOTEXT may be a relative path" ok || check "FCB_PDFTOTEXT may be a relative path" bad "$out"
out=$(run "$B/refused.pdf"); echo "$out" | grep -q "warning: This site did not serve the page" && check "a PDF that comes with a 403 is flagged as such" ok || check "a PDF that comes with a 403 is flagged as such" bad "$out"
echo "$pass passed, $fail failed"; [ $fail -eq 0 ]
