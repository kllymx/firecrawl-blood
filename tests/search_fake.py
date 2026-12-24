#!/usr/bin/env python3
"""`fcb search` and POST /v2/search against a fake SearXNG and a fake site, both on loopback.

    python3 tests/search_fake.py [path/to/fcb]"""
import json, os, subprocess, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

FCB = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.abspath("fcb")
HERE = os.path.dirname(os.path.abspath(__file__))
SEARX_LOG, SITE_LOG = [], []
CFG = {"mode": "ok"}

class Searx(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        SEARX_LOG.append((time.time(), self.path))
        m = CFG["mode"]
        site = f"http://127.0.0.1:{SITE_PORT}"
        results = [
            {"url": site + "/ok", "title": "A good page", "content": "Summary of the page", "engines": ["google cse"], "score": 2.0, "publishedDate": None},
            {"url": site + "/blocked/x", "title": "Barred by robots", "content": "no", "engines": ["bing"]},
            {"url": site + "/plan.pdf", "title": "Plan as PDF", "content": "pdf", "engines": ["yandex"]},
            {"url": "https://www.example.org/guide", "title": "Example", "content": "u", "engines": ["x"]},
        ]
        if m == "http500": return self.out(500, "boom", "text/plain")
        if m == "html": return self.out(200, "<html>captcha</html>", "text/html")
        if m == "allfail": return self.out(200, json.dumps({"results": [], "unresponsive_engines": [["duckduckgo", "CAPTCHA"], ["google cse", "Suspended: quota"]]}), "application/json")
        if m == "partial": return self.out(200, json.dumps({"results": results, "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]}), "application/json")
        return self.out(200, json.dumps({"results": results, "unresponsive_engines": []}), "application/json")
    def out(self, code, body, ctype):
        b = body.encode(); self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

class Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        SITE_LOG.append((time.time(), self.path))
        if self.path == "/robots.txt": return self.out(200, b"User-agent: *\nDisallow: /blocked\n", "text/plain")
        if self.path == "/ok": return self.out(200, b"<html><head><title>Good</title></head><body><main><h1>A good page</h1><p>" + b"useful text of the page. " * 12 + b"</p></main></body></html>", "text/html")
        if self.path == "/blocked/x": return self.out(200, b"<html><body><main>must not be read</main></body></html>", "text/html")
        if self.path == "/plan.pdf": return self.out(200, open(os.path.join(HERE, "mini.pdf"), "rb").read(), "application/pdf")
        self.out(404, b"no", "text/plain")
    def out(self, code, body, ctype):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def start(h):
    s = ThreadingHTTPServer(("127.0.0.1", 0), h); threading.Thread(target=s.serve_forever, daemon=True).start(); return s.server_address[1]
SEARX_PORT = start(Searx); SITE_PORT = start(Site)
SX = f"http://127.0.0.1:{SEARX_PORT}"

passed = failed = 0
def check(name, cond, detail=""):
    global passed, failed
    if cond: passed += 1; print(f"  ok    {name}")
    else: failed += 1; print(f"  FAIL  {name}  {detail}")

ENV = dict(os.environ, FIRECRAWL_CLOUD="off", FCB_SEARCH_DELAY_MS="0")
def fcb(args, env=None):
    e = dict(ENV); e.update(env or {})
    return subprocess.run([FCB, *args], capture_output=True, text=True, env=e, timeout=120)

print("the command line")
CFG["mode"] = "ok"; SEARX_LOG.clear()
r = fcb(["search", 'café olé "Köln" & crème', "--searxng", SX, "--limit", "3"])
check("results are printed, numbered, with url and snippet", r.returncode == 0 and "1. A good page" in r.stdout and f"http://127.0.0.1:{SITE_PORT}/ok" in r.stdout and "Summary of the page" in r.stdout, r.stdout[:300] + r.stderr[:200])
check("--limit cuts the list", r.stdout.count("\n1. ") + r.stdout.count("3. ") >= 1 and "4. " not in r.stdout, r.stdout)
check("the query arrived percent-encoded as UTF-8 (accents, quotes, & and spaces)", SEARX_LOG and SEARX_LOG[0][1] == "/search?q=caf%C3%A9%20ol%C3%A9%20%22K%C3%B6ln%22%20%26%20cr%C3%A8me&format=json&safesearch=0", SEARX_LOG[:1])
r = fcb(["search", "table", "of", "contents", "--searxng", SX, "--json", "--lang", "es", "--site", "example.org"])
d = json.loads(r.stdout)
check("--json is Firecrawl's shape, and --site keeps only that domain", d["success"] and [w["url"] for w in d["data"]["web"]] == ["https://www.example.org/guide"] and all(k in d["data"]["web"][0] for k in ("url", "title", "description")), r.stdout[:300])
check("several words without quotes make one query, --lang and --site go to SearXNG", SEARX_LOG[-1][1] == "/search?q=table%20of%20contents%20site%3Aexample.org&format=json&safesearch=0&language=es", SEARX_LOG[-1])
r = fcb(["search", "x"], env={"FCB_SEARXNG_URL": SX})
check("the address can come from FCB_SEARXNG_URL", r.returncode == 0 and "1. A good page" in r.stdout, r.stderr[:200])

print("engines that fail")
CFG["mode"] = "partial"
r = fcb(["search", "x", "--searxng", SX])
check("some engines down: results come back and the failure is a warning, not silence", r.returncode == 0 and "1. A good page" in r.stdout and "engine duckduckgo did not answer: CAPTCHA" in r.stderr, r.stderr)
r = fcb(["search", "x", "--searxng", SX, "--json"])
check("--json carries it as \"warning\"", "engine duckduckgo did not answer: CAPTCHA" in json.loads(r.stdout).get("warning", ""), r.stdout[-200:])
CFG["mode"] = "allfail"
r = fcb(["search", "x", "--searxng", SX])
check("all engines down: exit 1 and the reasons", r.returncode == 1 and "duckduckgo did not answer: CAPTCHA" in r.stderr and "google cse" in r.stderr, r.stderr)
r = fcb(["search", "x", "--searxng", SX, "--json"])
check("... and as JSON error", r.returncode == 1 and json.loads(r.stdout)["success"] is False, r.stdout)
CFG["mode"] = "html"
r = fcb(["search", "x", "--searxng", SX])
check("an HTML answer (captcha page, wrong address) is an error", r.returncode == 1 and "did not answer with JSON" in r.stderr, r.stderr)
CFG["mode"] = "http500"
r = fcb(["search", "x", "--searxng", SX])
check("HTTP 500 is an error", r.returncode == 1 and "HTTP 500" in r.stderr, r.stderr)
r = fcb(["search", "x", "--searxng", "http://127.0.0.1:1"])
check("SearXNG not running: a clear error", r.returncode == 1 and "not reachable" in r.stderr, r.stderr)
r = fcb(["search", "x"])
check("no address configured: says how to set it", r.returncode == 1 and "FCB_SEARXNG_URL" in r.stderr, r.stderr)

print("--scrape")
CFG["mode"] = "ok"; SITE_LOG.clear()
r = fcb(["search", "x", "--searxng", SX, "--scrape", "--limit", "3", "--delay", "400", "--json"])
d = json.loads(r.stdout); web = d["data"]["web"]
check("each result is fetched and converted", "useful text of the page" in web[0].get("markdown", ""), json.dumps(web[0])[:300])
check("robots.txt is obeyed: the forbidden page is not fetched, and is marked", "/blocked/x" not in [p for _, p in SITE_LOG] and web[1].get("scrape", {}).get("skipped") == "robots.txt", f"{SITE_LOG} {web[1]}")
check("a PDF result becomes text", "Antwerpen" in web[2].get("markdown", ""), json.dumps(web[2])[:200])
ts = [t for t, p in SITE_LOG if p in ("/ok", "/plan.pdf")]
check("pages on the same host are spaced by --delay", len(ts) == 2 and ts[1] - ts[0] >= 0.35, ts)

print("serve")
import socket
s = socket.socket(); s.bind(("127.0.0.1", 0)); SP = s.getsockname()[1]; s.close()
srv = subprocess.Popen([FCB, "serve", "--port", str(SP)], env=dict(ENV, FCB_SEARXNG_URL=SX, FCB_SEARCH_DELAY_MS="700"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(50):
    try: socket.create_connection(("127.0.0.1", SP), 0.2).close(); break
    except OSError: time.sleep(0.1)
def post(path, body):
    req = urllib.request.Request(f"http://127.0.0.1:{SP}{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
try:
    SEARX_LOG.clear(); SITE_LOG.clear()
    st, d = post("/v2/search", {"query": "café con leche", "limit": 2})
    check("POST /v2/search answers data.web[] with url, title, description", st == 200 and d["success"] and len(d["data"]["web"]) == 2 and all(k in d["data"]["web"][0] for k in ("url", "title", "description")), (st, str(d)[:300]))
    check("serve reaches the configured SearXNG although it is on loopback and serve refuses private targets", len(SEARX_LOG) == 1, SEARX_LOG)
    SEARX_LOG.clear()
    other = SITE_PORT
    st, d = post("/v2/search", {"query": "x", "searxng": f"http://127.0.0.1:{other}", "searxngUrl": f"http://127.0.0.1:{other}", "baseUrl": f"http://127.0.0.1:{other}", "url": f"http://127.0.0.1:{other}"})
    check("a SearXNG address in the request is ignored", st == 200 and len(SEARX_LOG) == 1 and "/search" not in [p for _, p in SITE_LOG], (SEARX_LOG, SITE_LOG))
    t0 = time.time(); SEARX_LOG.clear()
    post("/v2/search", {"query": "a"}); post("/v2/search", {"query": "b"})
    check("two searches in a row are spaced (0.7 s, give or take the arrival)", len(SEARX_LOG) == 2 and SEARX_LOG[1][0] - SEARX_LOG[0][0] >= 0.5, [round(t - SEARX_LOG[0][0], 2) for t, _ in SEARX_LOG])
    SITE_LOG.clear()
    st, d = post("/v2/search", {"query": "x", "limit": 3, "scrapeOptions": {"formats": ["markdown"]}})
    web = d["data"]["web"]
    check("the URLs in the results are still refused as private targets by serve", st == 200 and all("markdown" not in w for w in web[:3]) and ("private" in web[0].get("scrape", {}).get("error", "").lower() or "not allowed" in web[0].get("scrape", {}).get("error", "").lower()), json.dumps(web[0])[:300])
    check("... and nothing was requested from them", [p for _, p in SITE_LOG if p != "/robots.txt"] == [], SITE_LOG)
    st, d = post("/v2/search", {})
    check("a request without query is a 400", st == 400 and not d["success"], (st, d))
    CFG["mode"] = "allfail"
    st, d = post("/v2/search", {"query": "x"})
    check("all engines down is a 502 with the reasons", st == 502 and "duckduckgo" in d["error"], (st, d))
    CFG["mode"] = "ok"
finally:
    srv.kill(); srv.wait()
srv = subprocess.Popen([FCB, "serve", "--port", str(SP), "--allow-private"], env=dict(ENV, FCB_SEARXNG_URL=SX), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(50):
    try: socket.create_connection(("127.0.0.1", SP), 0.2).close(); break
    except OSError: time.sleep(0.1)
try:
    SITE_LOG.clear()
    st, d = post("/v2/search", {"query": "x", "limit": 3, "scrapeOptions": {"formats": ["markdown"]}})
    web = d["data"]["web"]
    check("with --allow-private the same results are scraped (so the refusal above was the policy)", "useful text" in web[0].get("markdown", "") and web[1].get("scrape", {}).get("skipped") == "robots.txt", json.dumps(web[0])[:200])
finally:
    srv.kill(); srv.wait()

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
