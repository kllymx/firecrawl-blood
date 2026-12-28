#!/usr/bin/env python3
"""Polite crawling against a local site that logs every request: pause between requests,
simultaneous connections, robots.txt (Disallow and Crawl-delay), and Retry-After (seconds,
HTTP date, cap and total budget).

    python3 tests/crawl_polite.py [path/to/fcb]"""
import atexit, email.utils, os, subprocess, sys, threading, tempfile, shutil, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FCB = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.abspath("fcb")
LOG = []          # (time, path)
ACTIVE = [0, 0]   # current, max
LOCK = threading.Lock()
CFG = {"robots": "User-agent: *\nDisallow: /private\n", "slow": 0.0, "retry_once": set(), "retried": set(),
       "always_429": set(), "retry_after": "1", "date_retry": set(), "sitemap_404": False}

def page(title, links):
    body = "".join(f'<a href="{l}">{l}</a> ' for l in links)
    return f"<html><head><title>{title}</title></head><body><main><h1>{title}</h1><p>{'text of the page ' * 12}</p>{body}</main></body></html>"

SITE = {
    "/": page("Home", ["/guide/a", "/guide/b", "/news/x", "/private/p"]),
    "/guide/a": page("Guide A", ["/guide/a1", "/guide/a2", "/guide/b"]),
    "/guide/b": page("Guide B", ["/guide/b1", "/news/y"]),
    "/guide/a1": page("Guide A1", []), "/guide/a2": page("Guide A2", ["/guide/a1"]), "/guide/b1": page("Guide B1", []),
    "/news/x": page("News X", []), "/news/y": page("News Y", []),
    "/private/p": page("Private", []),
}
SITE["/map/sitemap-only"] = page("Only in the sitemap", [])
SITE["/forbid-link"] = page("Forbid link", ["/forbid-html"])

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        with LOCK:
            LOG.append((time.time(), self.path)); ACTIVE[0] += 1; ACTIVE[1] = max(ACTIVE[1], ACTIVE[0])
        try:
            time.sleep(CFG["slow"])
            port = self.server.server_address[1]
            if self.path == "/robots.txt": return self.send(200, CFG["robots"].replace("{port}", str(port)), "text/plain")
            if self.path == "/sitemap.xml":
                if CFG["sitemap_404"]: return self.send(404, "no", "text/plain")
                return self.send(200, '<?xml version="1.0"?><urlset>' + "".join(f"<url><loc>http://127.0.0.1:{port}{p}</loc></url>" for p in ["/guide/a", "/map/sitemap-only"]) + "</urlset>", "application/xml")
            if self.path == "/sitemap_index.xml": return self.send(200, f"<sitemapindex><sitemap><loc>http://127.0.0.1:{port}/sub.xml</loc></sitemap></sitemapindex>", "application/xml")
            if self.path == "/sub.xml": return self.send(200, f"<urlset><url><loc>http://127.0.0.1:{port}/sub/page</loc></url></urlset>", "application/xml")
            if self.path == "/sub/page": return self.send(200, page("In sub", []), "text/html")
            if self.path == "/forbid-html":
                if "markdown" in (self.headers.get("Accept") or ""):
                    return self.send(403, "no", "text/plain")
                return self.send(200, page("Forbidden HTML", []), "text/html")
            if self.path in CFG["always_429"]:
                self.send_response(429); self.send_header("Retry-After", CFG["retry_after"]); self.send_header("Content-Length", "0"); self.end_headers(); return
            if self.path in CFG["retry_once"] and self.path not in CFG["retried"]:
                CFG["retried"].add(self.path)
                hdr = CFG["retry_after"]
                if self.path in CFG["date_retry"]:
                    hdr = email.utils.formatdate(time.time() + 2, usegmt=True)
                self.send_response(429); self.send_header("Retry-After", hdr); self.send_header("Content-Length", "0"); self.end_headers(); return
            if self.path in SITE: return self.send(200, SITE[self.path], "text/html")
            self.send(404, "no", "text/plain")
        finally:
            with LOCK: ACTIVE[0] -= 1
    def send(self, code, body, ctype):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

srv = ThreadingHTTPServer(("127.0.0.1", 0), H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"

passed = failed = 0
def check(name, cond, detail=""):
    global passed, failed
    if cond: passed += 1; print(f"  ok    {name}")
    else: failed += 1; print(f"  FAIL  {name}  {detail}")

def run(args, timeout=120):
    LOG.clear(); ACTIVE[0] = ACTIVE[1] = 0
    t0 = time.time()
    r = subprocess.run([FCB, *args], capture_output=True, text=True, env=dict(os.environ, FIRECRAWL_CLOUD="off"), timeout=timeout)
    return r, time.time() - t0
def fetched(): return [p for _, p in LOG]
def pages_only(): return [p for p in fetched() if p not in ("/robots.txt", "/sitemap.xml", "/sitemap_index.xml", "/sub.xml")]

print("robots.txt and scope")
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50"])
p = pages_only()
check("robots.txt is read first", fetched()[0] == "/robots.txt", fetched()[:2])
check("a Disallow'd path is never requested", not any(x.startswith("/private") for x in p), p)
check("the page it hid is reported as skipped by robots.txt", "/private/p" in r.stdout, r.stdout[-200:])
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--ignore-robots", "--limit", "50"])
check("--ignore-robots requests it", any(x.startswith("/private") for x in pages_only()))

print("pace and connections")
CFG["slow"] = 0.05
r, el = run(["crawl", BASE + "/", "--delay", "300", "--entire-domain", "--limit", "6", "--concurrency", "8", "--per-domain", "8"])
ts = [t for t, pth in LOG if pth not in ("/robots.txt",)]
gaps = [b - a for a, b in zip(ts, ts[1:])]
check("--delay 300 spaces the starts of requests (min gap >= 0.24 s)", len(ts) >= 6 and min(gaps) >= 0.24, f"gaps={[round(g,2) for g in gaps]}")
CFG["slow"] = 0.4
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "9", "--concurrency", "8", "--per-domain", "2"])
check("--per-domain 2 never has more than 2 requests open", ACTIVE[1] <= 2, f"max={ACTIVE[1]}")
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "9", "--concurrency", "8", "--per-domain", "8"])
check("with --per-domain 8 it does go parallel (sanity check of the measurement)", ACTIVE[1] >= 3, f"max={ACTIVE[1]}")
CFG["slow"] = 0.0
r, el = run(["crawl", BASE + "/", "--entire-domain", "--limit", "6"])
ts = [t for t, pth in LOG if pth != "/robots.txt"]
check("the default is polite: >= 0.45 s between starts, <= 2 connections", min(b - a for a, b in zip(ts, ts[1:])) >= 0.45 and ACTIVE[1] <= 2, f"max={ACTIVE[1]}")
CFG["robots"] = "User-agent: *\nCrawl-delay: 2\n"
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "3"])
ts = [t for t, pth in LOG if pth != "/robots.txt"]
check("robots.txt Crawl-delay: 2 is honoured over --delay 0", len(ts) >= 3 and min(b - a for a, b in zip(ts, ts[1:])) >= 1.9 and "asks for a 2000 ms pause" in r.stderr, f"{[round(b-a,2) for a,b in zip(ts,ts[1:])]} {r.stderr[:200]}")
CFG["robots"] = "User-agent: *\nCrawl-delay: 0.4\nSitemap: {port_url}/sitemap_index.xml\n".replace("{port_url}", BASE)
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "3"])
ts = [t for t, _ in LOG]
check("Crawl-delay may have decimals, and sitemaps are paced too", "/sitemap_index.xml" in fetched() and "/sub.xml" in fetched() and min(b - a for a, b in zip(ts, ts[1:])) > 0.33, [round(b - a, 2) for a, b in zip(ts, ts[1:])])
CFG["robots"] = "User-agent: *\nCrawl-delay: 0.5\nDisallow: /private\n\nUser-agent: FirecrawlAgent\nCrawl-delay: 0.05\n"
CFG["sitemap_404"] = True
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "3"])
ts = [t for t, pth in LOG if pth != "/robots.txt"]
check("a Crawl-delay for FirecrawlAgent does not replace the one for *", len(ts) >= 3 and min(b - a for a, b in zip(ts, ts[1:])) >= 0.45 and "500 ms" in r.stderr, ([round(b - a, 2) for a, b in zip(ts, ts[1:])], r.stderr[:200]))
CFG["sitemap_404"] = False
CFG["robots"] = "User-agent: *\nDisallow: /private\n"

print("Retry-After")
CFG["retry_once"] = {"/guide/a"}; CFG["retried"] = set(); CFG["retry_after"] = "1"
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "3"])
check("429 with Retry-After: 1 is waited out and retried once", fetched().count("/guide/a") == 2 and "/guide/a" in r.stdout, f"{fetched()} {r.stdout[:100]}")
ts = [t for t, pth in LOG]; at = [i for i, (_, pth) in enumerate(LOG) if pth == "/guide/a"]
check("Retry-After holds the whole crawl back", len(at) == 2 and at[1] - at[0] <= 2 and ts[at[1]] - ts[at[0]] > 0.9, LOG)
CFG["retry_once"] = set()

CFG["retry_once"] = {"/guide/a"}; CFG["retried"] = set(); CFG["date_retry"] = {"/guide/a"}; CFG["retry_after"] = "1"
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "3"])
check("429 with Retry-After as an HTTP date is waited out and retried once", fetched().count("/guide/a") == 2 and "/guide/a" in r.stdout and el > 0.9, f"{fetched()} {el}")
CFG["retry_once"] = set(); CFG["date_retry"] = set()

CFG["retry_once"] = {"/guide/a"}; CFG["retried"] = set(); CFG["retry_after"] = "3600"
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "3"])
check("a Retry-After over 60 s is not waited for", el < 2 and fetched().count("/guide/a") == 1 and "429" in r.stdout, f"{el} {fetched()} {r.stdout[:200]}")
CFG["retry_once"] = set(); CFG["retry_after"] = "1"

SITE["/retry-hub"] = page("Hub", ["/r1", "/r2", "/r3", "/r4", "/r5"])
for i in range(1, 6): SITE[f"/r{i}"] = page(f"R{i}", [])
CFG["always_429"] = {f"/r{i}" for i in range(1, 6)}
r, el = run(["crawl", BASE + "/retry-hub", "--delay", "0", "--entire-domain", "--limit", "6", "--concurrency", "1", "--per-domain", "1", "--retry-budget", "1500"])
seen_429 = [p for p in fetched() if p.startswith("/r") and p[2:].isdigit()]
check("the Retry-After budget stops a site that answers 429 to everything", el < 2.5 and len(seen_429) == 6 and r.stdout.count("HTTP 429") == 5, f"el={el:.2f} seen={seen_429} out={r.stdout[:300]}")
CFG["always_429"] = set()

CFG["sitemap_404"] = True
r, el = run(["crawl", BASE + "/forbid-link", "--delay", "300", "--entire-domain", "--limit", "2"])
CFG["sitemap_404"] = False
seq = [(t, pth) for t, pth in LOG if pth not in ("/robots.txt", "/sitemap.xml")]
gaps = [b[0] - a[0] for a, b in zip(seq, seq[1:])]
check("a 4xx retry for HTML takes its own pacing turn", len(seq) == 3 and [p for _, p in seq].count("/forbid-html") == 2 and min(gaps) >= 0.24 and "/forbid-html" in r.stdout and r.returncode == 0, ([(round(t - seq[0][0], 2), p) for t, p in seq], r.stdout[:200], r.stderr[:200]))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
