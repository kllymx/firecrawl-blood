#!/bin/sh
# PDF limits and hygiene with stand-in pdftotext programs: opt-in flag, time limit, warning,
# output cap, failures, and the child's environment. Usage: sh tests/pdf_limits.sh path/to/fcb
PDFTXT=$(command -v pdftotext 2>/dev/null || true)
if [ -z "$PDFTXT" ] || [ ! -x "$PDFTXT" ]; then
  echo "skip: pdftotext (poppler-utils) is not installed"
  exit 0
fi
FCB=$(realpath "${1:-./fcb}")
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d)
trap 'kill $SRV 2>/dev/null; rm -rf "$T"' EXIT
cp "$HERE/mini.pdf" "$T/mini.pdf"
printf '#!/bin/sh\nexec sleep 30\n' > "$T/sleep.sh"
printf '#!/bin/sh\necho $$ > %s/timeout_pid\nexec sleep 30\n' "$T" > "$T/slowpid.sh"
printf '#!/bin/sh\nexec yes aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n' > "$T/flood.sh"
printf '#!/bin/sh\nexit 3\n' > "$T/fail.sh"
printf '#!/bin/sh\nprintf "\\f\\f"\n' > "$T/blank.sh"
printf '#!/bin/sh\nprintf "First page\\f\\fThird page\\f"\n' > "$T/warnpage.sh"
printf '#!/bin/sh\nprintf "First page\\fSecond page\\f"\n' > "$T/text.sh"
printf '#!/bin/sh\nsleep 1\nprintf "First page\\f"\n' > "$T/one.sh"
printf '#!/bin/sh\nenv\necho "ARGS: $*"\necho "CPU: $(ulimit -t) MEMORY: $(ulimit -v)"\n' > "$T/env.sh"
printf '#!/bin/sh\necho $$ > %s/pid\nexec sleep 40\n' "$T" > "$T/slow.sh"
cat > "$T/srv.py" <<'PY'
import gzip, http.server, os, sys
os.chdir(sys.argv[1]); pdf = open("mini.pdf", "rb").read()
P = {"/mini.pdf": ("application/pdf", pdf, 0), "/gz.pdf": ("application/pdf", gzip.compress(pdf), 1), "/gz.bin": ("application/octet-stream", gzip.compress(pdf), 1),
     "/rawbin": ("application/octet-stream", pdf, 0), "/bom": ("application/octet-stream", b"\xef\xbb\xbf\n" + pdf, 0),
     "/": ("text/html", b"<main><p>Home</p><a href=\"/mini.pdf\">pdf</a></main>", 0),
     "/eight/": ("text/html", ("<main><p>Eight</p>" + "".join(f'<a href="/eight/p{i}.pdf">p{i}</a>' for i in range(8)) + "</main>").encode(), 0),
     "/robots.txt": ("text/plain", b"User-agent: *\n", 0),
     "/about.html": ("text/html", b"<main><p>Files begin with %PDF-1.7 bytes</p></main>", 0)}
NAMES = {"/1810.04805": ("application/pdf", pdf, 0), "/1810.04805v2": ("application/pdf", pdf, 0), "/PLAN.PDF": ("application/pdf", pdf, 0)}
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(s):
        if s.path in P: t, b, z = P[s.path]
        elif s.path.startswith("/eight/p") and s.path.endswith(".pdf"): t, b, z = "application/pdf", pdf, 0
        elif s.path in NAMES: t, b, z = NAMES[s.path]
        elif s.path.replace("refused", "mini") in P: t, b, z = P[s.path.replace("refused", "mini")]
        else:
            s.send_response(404); s.send_header("Content-Length", "0"); s.end_headers(); return
        s.send_response(403 if "refused" in s.path else 200); s.send_header("Content-Type", t); s.send_header("Content-Length", str(len(b)))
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
run() { FIRECRAWL_CLOUD=off "$FCB" scrape "${1:-$URL}" --markdown --pdf 2>&1; }
ms() { python3 -c 'import time; print(int(time.time()*1000))'; }

out=$(FCB_PDFTOTEXT="$PDFTXT" run); echo "$out" | grep -q "Antwerpen (Belgium)" && check "the real pdftotext reads the sample" ok || check "the real pdftotext reads the sample" bad "$out"

out=$(FIRECRAWL_CLOUD=off FCB_PDFTOTEXT="$PDFTXT" "$FCB" scrape "$URL" --markdown 2>&1); rc=$?
echo "$out" | grep -q "Antwerpen" && check "PDFs are not read without --pdf" bad "$out" || { [ "$rc" -ne 0 ] && echo "$out" | grep -q "is not parsed on this machine"; } && check "PDFs are not read without --pdf" ok || check "PDFs are not read without --pdf" bad "rc=$rc $out"
out=$(FIRECRAWL_CLOUD=off "$FCB" scrape "$URL" --markdown --no-pdf 2>&1); rc=$?
echo "$out" | grep -q "unknown flag --no-pdf" && [ "$rc" -eq 2 ] && check "--no-pdf is not a flag: only --pdf exists" ok || check "--no-pdf is not a flag: only --pdf exists" bad "rc=$rc $out"

s=$(date +%s); out=$(FCB_PDFTOTEXT="$T/sleep.sh" FCB_PDF_TIMEOUT=2 run); e=$(date +%s)
echo "$out" | grep -q "took more than 2s" && [ $((e-s)) -le 6 ] && check "a hung pdftotext is stopped at the time limit" ok || check "a hung pdftotext is stopped at the time limit" bad "$out in $((e-s))s"

rm -f "$T/timeout_pid"; t0=$(ms)
out=$(FIRECRAWL_CLOUD=off FCB_PDFTOTEXT="$T/slowpid.sh" FCB_PDF_TIMEOUT=3 "$FCB" scrape "$URL" --markdown --pdf --timeout 400 2>&1); rc=$?
t1=$(ms); took=$((t1-t0)); sleep 0.3
if [ "$rc" -ne 0 ] && echo "$out" | grep -q "took more than" && [ "$took" -le 1500 ]; then
  if [ -s "$T/timeout_pid" ] && ! kill -0 "$(cat "$T/timeout_pid")" 2>/dev/null; then check "--timeout covers the PDF step and leaves no child" ok; else check "--timeout covers the PDF step and leaves no child" bad "pid $(cat "$T/timeout_pid" 2>/dev/null) took ${took}ms $out"; fi
else check "--timeout covers the PDF step and leaves no child" bad "rc=$rc took=${took}ms $out"; fi

out=$(FCB_PDFTOTEXT="$T/flood.sh" FCB_PDF_MAX_TEXT=200000 run); echo "$out" | grep -q "larger than 200000 bytes" && check "text beyond the cap is cut off" ok || check "text beyond the cap is cut off" bad "$out"
out=$(FCB_PDFTOTEXT="$T/fail.sh" run); echo "$out" | grep -q "exit 3" && check "a failing pdftotext is reported" ok || check "a failing pdftotext is reported" bad "$out"
out=$(FCB_PDFTOTEXT="$T/blank.sh" run); echo "$out" | grep -q "no text in it" && check "a PDF without text is an error, not an empty page" ok || check "a PDF without text is an error, not an empty page" bad "$out"
out=$(FCB_PDFTOTEXT=/nonexistent/pdftotext run); echo "$out" | grep -q "does not exist" && check "a wrong FCB_PDFTOTEXT is reported" ok || check "a wrong FCB_PDFTOTEXT is reported" bad "$out"

out=$(FCB_PDFTOTEXT="$T/warnpage.sh" run)
echo "$out" | grep -q "First page" && echo "$out" | grep -q "Third page" && echo "$out" | grep -q "warning: 1 pages had no text; they may be scans and need OCR" && check "blank PDF pages warn on stderr, without an error" ok || check "blank PDF pages warn on stderr, without an error" bad "$out"
out=$(FIRECRAWL_CLOUD=off FCB_PDFTOTEXT="$T/warnpage.sh" "$FCB" scrape "$URL" --pdf 2>/dev/null)
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); d=j["data"]; assert j["success"] is True; assert "blocked" not in d; assert "had no text" in d["warning"]' 2>/dev/null && check "a blank-page warning is in the JSON and is not blocked" ok || check "a blank-page warning is in the JSON and is not blocked" bad "$out"

out=$(FIRECRAWL_CLOUD=off FCB_PDFTOTEXT="$T/text.sh" "$FCB" scrape "http://127.0.0.1:$PORT/1810.04805" --pdf 2>/dev/null)
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); assert j["data"]["metadata"]["title"] == "1810.04805"' 2>/dev/null && check "an arXiv id keeps its name as the PDF title" ok || check "an arXiv id keeps its name as the PDF title" bad "$out"
out=$(FIRECRAWL_CLOUD=off FCB_PDFTOTEXT="$T/text.sh" "$FCB" scrape "http://127.0.0.1:$PORT/PLAN.PDF" --pdf 2>/dev/null)
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); assert j["data"]["metadata"]["title"] == "PLAN"' 2>/dev/null && check "an upper-case .PDF extension is dropped from the title" ok || check "an upper-case .PDF extension is dropped from the title" bad "$out"

out=$(FIRECRAWL_API_KEY=fc-secret-123 ANTHROPIC_API_KEY=sk-hidden FCB_PDFTOTEXT="$T/env.sh" run)
echo "$out" | grep -q "secret-123\|sk-hidden" && check "the child does not see the caller's secrets" bad "$out" || check "the child does not see the caller's secrets" ok
echo "$out" | grep -q "^PATH=/usr/bin:/bin" && check "the child gets a minimal environment" ok || check "the child gets a minimal environment" bad "$out"
echo "$out" | grep -q "ARGS: -layout -enc UTF-8 -q - -" && check "arguments are passed as a vector (no shell)" ok || check "arguments are passed as a vector (no shell)" bad "$out"
echo "$out" | grep -q "CPU: [0-9]* MEMORY: " && check "the child's CPU time is limited" ok || check "the child's CPU time is limited" bad "$out"

B="http://127.0.0.1:$PORT"
for p in gz.pdf gz.bin rawbin bom; do out=$(run "$B/$p"); echo "$out" | grep -q "Antwerpen (Belgium)" && check "a PDF served as $p is read" ok || check "a PDF served as $p is read" bad "$out"; done
out=$(run "$B/about.html"); echo "$out" | grep -q "Files begin with" && check "a web page that mentions %PDF- is still a web page" ok || check "a web page that mentions %PDF- is still a web page" bad "$out"

for sig in HUP TERM KILL; do
  rm -f "$T/pid"; FIRECRAWL_CLOUD=off TMPDIR="$T" FCB_PDFTOTEXT="$T/slow.sh" "$FCB" scrape "$URL" --pdf > /dev/null 2>&1 & F=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do [ -s "$T/pid" ] && break; sleep 0.2; done
  kill -$sig $F; wait $F 2>/dev/null; sleep 1
  if [ -s "$T/pid" ] && ! kill -0 "$(cat "$T/pid")" 2>/dev/null; then check "SIG$sig leaves no pdftotext" ok; else check "SIG$sig leaves no pdftotext" bad "pid $(cat "$T/pid")"; kill -9 "$(cat "$T/pid")" 2>/dev/null; fi
done
cd "$T" && ln -s "$PDFTXT" rel && out=$(FCB_PDFTOTEXT=rel run); echo "$out" | grep -q "Antwerpen" && check "FCB_PDFTOTEXT may be a relative path" ok || check "FCB_PDFTOTEXT may be a relative path" bad "$out"
out=$(run "$B/refused.pdf"); echo "$out" | grep -q "warning: This site did not serve the page" && check "a PDF that comes with a 403 is flagged as such" ok || check "a PDF that comes with a 403 is flagged as such" bad "$out"
out=$(FIRECRAWL_CLOUD=off "$FCB" scrape "$B/refused.pdf" --pdf 2>/dev/null)
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); d=j["data"]; assert d.get("blocked") is True; assert "did not serve" in d.get("warning","")' 2>/dev/null && check "a blocked PDF is still marked blocked in JSON" ok || check "a blocked PDF is still marked blocked in JSON" bad "$out"

out=$(FIRECRAWL_CLOUD=off FCB_PDFTOTEXT="$T/warnpage.sh" "$FCB" crawl "$B/" --pdf 2>"$T/crawl.err")
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); ps=[p for p in j["data"] if p["metadata"]["url"].endswith("/mini.pdf")]; assert len(ps)==1; p=ps[0]; assert "blocked" not in p; assert "had no text" in p.get("warning","")' 2>/dev/null && grep -q "warning:.*had no text" "$T/crawl.err" && check "crawl carries the blank-page warning in JSON and stderr" ok || check "crawl carries the blank-page warning in JSON and stderr" bad "$out / $(cat "$T/crawl.err")"

out=$(FIRECRAWL_CLOUD=off "$FCB" crawl "$B/" --pdf --limit 5 2>/dev/null)
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); assert j["total"] >= 1' 2>/dev/null && check "crawl --pdf reads linked PDFs" ok || check "crawl --pdf reads linked PDFs" bad "$out"
out=$(FIRECRAWL_CLOUD=off "$FCB" crawl "$B/" --limit 5 2>/dev/null)
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); assert not any(p["metadata"]["url"].endswith(".pdf") for p in j["data"])' 2>/dev/null && check "crawl leaves PDF links alone without --pdf" ok || check "crawl leaves PDF links alone without --pdf" bad "$out"

out=$(FIRECRAWL_CLOUD=off FCB_PDFTOTEXT="$T/one.sh" "$FCB" crawl "$B/eight/" --pdf --limit 20 --concurrency 8 --timeout 15000 2>"$T/eight.err")
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); pdfs=[p for p in j["data"] if p["metadata"]["url"].endswith(".pdf")]; assert j["total"]==9; assert j["errors"]==[]; assert len(pdfs)==8; assert all("First page" in p["markdown"] for p in pdfs)' 2>/dev/null && check "crawl with 8 concurrent PDFs waits for slots and loses none" ok || check "crawl with 8 concurrent PDFs waits for slots and loses none" bad "$out / $(cat "$T/eight.err")"

rm -f "$T/timeout_pid"; t0=$(ms)
out=$(FIRECRAWL_CLOUD=off FCB_PDFTOTEXT="$T/slowpid.sh" FCB_PDF_TIMEOUT=3 "$FCB" crawl "$B/" --pdf --timeout 400 2>&1); rc=$?
t1=$(ms); took=$((t1-t0)); sleep 0.3
printf '%s\n' "$out" | python3 -c 'import json,sys; j=json.load(sys.stdin); assert any("took more than" in e for e in j["errors"])' 2>/dev/null && [ "$took" -le 2000 ] && { [ ! -s "$T/timeout_pid" ] || ! kill -0 "$(cat "$T/timeout_pid")" 2>/dev/null; } && check "crawl --timeout covers the PDF step" ok || check "crawl --timeout covers the PDF step" bad "rc=$rc took=${took}ms $out"
echo "$pass passed, $fail failed"; [ $fail -eq 0 ]
