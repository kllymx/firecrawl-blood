#!/usr/bin/env python3
"""serve with PDFs: opt-in flag, warnings, deadline, and slow PDFs not blocking HTML.

Loopback only. Usage: python3 tests/serve_pdf.py ./fcb
"""
import concurrent.futures, http.client, http.server, json, os, socket, subprocess, sys, tempfile, threading, time

FCB = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./fcb")
HERE = os.path.dirname(os.path.abspath(__file__))
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("FCB_", "FIRECRAWL"))} | {"FIRECRAWL_CLOUD": "off"}
PDF = open(os.path.join(HERE, "mini.pdf"), "rb").read()
results = []
def check(name, ok, got=""):
    results.append(bool(ok)); print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     got: {str(got)[:500]}"), flush=True)

class QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address): pass

class Site:
    def __init__(self):
        site = self
        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def do_GET(self):
                if self.path == "/mini.pdf": t, b = "application/pdf", PDF
                elif self.path == "/page.html": t, b = "text/html", b"<main><p>Hello HTML</p></main>"
                else:
                    self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
                self.send_response(200); self.send_header("Content-Type", t); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        self.s = QuietServer(("127.0.0.1", 0), H); self.s.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.s.server_address[1]}"
        threading.Thread(target=self.s.serve_forever, daemon=True).start()

def free_port():
    s = socket.create_server(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

def start_serve(args, extra_env):
    port = free_port()
    p = subprocess.Popen([FCB, "serve", "--port", str(port), "--allow-private", *args], env=ENV | extra_env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    for _ in range(100):
        if p.poll() is not None: raise RuntimeError(f"serve exited {p.returncode}: {p.stderr.read()}")
        try: socket.create_connection(("127.0.0.1", port), 0.5).close(); return p, port
        except OSError: time.sleep(0.05)
    p.kill(); raise RuntimeError("serve did not listen")

def stop(p):
    if p.poll() is None: p.terminate()
    try: p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill(); p.wait(timeout=5)

def ask(port, body, timeout=30):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request("POST", "/v2/scrape", json.dumps(body), {"Content-Type": "application/json"})
        r = c.getresponse(); return r.status, r.read().decode("utf-8", "replace")
    except (OSError, http.client.HTTPException) as e:
        return 0, repr(e)
    finally: c.close()

def parse(port, body, timeout=30):
    st, text = ask(port, body, timeout)
    try: return st, json.loads(text)
    except ValueError: return st, text

def script(path, text):
    with open(path, "w") as f: f.write(text)
    os.chmod(path, 0o755)

def wait_dead(pidfile, timeout=4):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not os.path.exists(pidfile): return True
        pids = [int(x) for x in open(pidfile).read().split() if x.strip().isdigit()]
        alive = []
        for pid in pids:
            try: os.kill(pid, 0); alive.append(pid)
            except ProcessLookupError: pass
        if not alive: return True
        time.sleep(0.1)
    return False

T = tempfile.mkdtemp(prefix="fcb-serve-pdf-")
site = Site()
servers = []
try:
    text_sh = os.path.join(T, "text.sh"); script(text_sh, "#!/bin/sh\nprintf 'First page\\fSecond page\\f'\n")
    warn_sh = os.path.join(T, "warn.sh"); script(warn_sh, "#!/bin/sh\nprintf 'First page\\f\\fThird page\\f'\n")
    pids = os.path.join(T, "pids")
    slow_sh = os.path.join(T, "slow.sh"); script(slow_sh, f"#!/bin/sh\necho $$ >> {pids}\nexec sleep 20\n")
    flaky_count = os.path.join(T, "flaky_count")
    flaky_sh = os.path.join(T, "flaky.sh")
    script(flaky_sh, f"#!/bin/sh\nn=0\n[ -f {flaky_count} ] && n=$(cat {flaky_count})\nn=$((n+1))\necho $n > {flaky_count}\nif [ $n -le 4 ]; then exit 3; fi\nprintf 'First page\\f'\n")
    single_pid = os.path.join(T, "single_pid")
    slow_single = os.path.join(T, "slow_single.sh"); script(slow_single, f"#!/bin/sh\necho $$ > {single_pid}\nexec sleep 5\n")

    # Without --pdf, serve keeps the 0.3.1 behaviour.
    p, port = start_serve([], {"FCB_PDFTOTEXT": text_sh}); servers.append(p)
    st, j = parse(port, {"url": site.url + "/mini.pdf"})
    check("serve without --pdf does not read PDFs", st == 502 and isinstance(j, dict) and j.get("success") is False and "is not parsed on this machine" in j.get("error", ""), (st, j))
    stop(p)

    # With --pdf, warnings are in the JSON and not blocked.
    p, port = start_serve(["--pdf"], {"FCB_PDFTOTEXT": warn_sh}); servers.append(p)
    st, j = parse(port, {"url": site.url + "/mini.pdf"})
    d = j.get("data", {}) if isinstance(j, dict) else {}
    check("serve with --pdf returns PDF text with a blank-page warning and no blocked", st == 200 and j.get("success") is True and "had no text" in d.get("warning", "") and "blocked" not in d, (st, j))
    st, j = parse(port, {"url": site.url + "/page.html"})
    check("serve with --pdf still serves HTML", st == 200 and "Hello HTML" in j.get("data", {}).get("markdown", ""), (st, j))
    stop(p)

    # A failed conversion releases its slot.
    p, port = start_serve(["--pdf"], {"FCB_PDFTOTEXT": flaky_sh}); servers.append(p)
    codes = [parse(port, {"url": site.url + "/mini.pdf"}) for _ in range(5)]
    ok_flaky = all(st == 502 and isinstance(j, dict) and "exit 3" in j.get("error", "") for st, j in codes[:4]) and codes[4][0] == 200 and codes[4][1].get("success") is True
    check("a failed PDF conversion releases its slot", ok_flaky, [(st, j.get("error") if isinstance(j, dict) else j) for st, j in codes])
    stop(p)

    # 36 slow PDFs must not hold the workers: 4 convert, the rest fail at once, HTML answers fast.
    if os.path.exists(pids): os.remove(pids)
    p, port = start_serve(["--pdf"], {"FCB_PDFTOTEXT": slow_sh}); servers.append(p)
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=36)
    futs = [ex.submit(ask, port, {"url": site.url + "/mini.pdf"}, 12) for _ in range(36)]
    deadline = time.time() + 4
    lines = []
    while time.time() < deadline:
        if os.path.exists(pids):
            lines = [x for x in open(pids).read().splitlines() if x.strip()]
            if len(lines) >= 4: break
        time.sleep(0.05)
    check("no more than four PDF conversions run at once", 1 <= len(lines) <= 4, lines)
    t0 = time.time(); st, body = ask(port, {"url": site.url + "/page.html"}, 5); dt = time.time() - t0
    check("an HTML request answers quickly behind 36 slow PDFs", st == 200 and "Hello HTML" in body and dt < 3.0, (st, round(dt, 2), body[:120]))
    lines2 = [x for x in open(pids).read().splitlines() if x.strip()] if os.path.exists(pids) else []
    check("the PDF limit of four holds while the burst is in flight", 1 <= len(lines2) <= 4, lines2)
    stop(p)
    for f in futs:
        try: f.result(timeout=3)
        except Exception: pass
    ex.shutdown(wait=False)
    check("killing serve leaves no PDF child behind", wait_dead(pids, 4), open(pids).read() if os.path.exists(pids) else "")

    # A serve request obeys its --timeout budget through the PDF step.
    if os.path.exists(single_pid): os.remove(single_pid)
    p, port = start_serve(["--pdf", "--timeout", "500"], {"FCB_PDFTOTEXT": slow_single}); servers.append(p)
    t0 = time.time(); st, j = parse(port, {"url": site.url + "/mini.pdf"}, 6); dt = time.time() - t0
    err = j.get("error", "") if isinstance(j, dict) else str(j)
    check("serve --timeout bounds the PDF step", st == 502 and dt < 2.0 and "took more than" in err, (st, round(dt, 2), j))
    time.sleep(0.2)
    check("a timed out serve conversion leaves no child behind", wait_dead(single_pid, 3), open(single_pid).read() if os.path.exists(single_pid) else "")
    stop(p)
finally:
    for p in servers: stop(p)
    site.s.shutdown()
    import shutil; shutil.rmtree(T, ignore_errors=True)

print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
