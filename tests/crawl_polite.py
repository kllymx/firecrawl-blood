#!/usr/bin/env python3
"""Polite crawling against a local site that logs every request: pause between requests,
simultaneous connections, robots.txt (Disallow and Crawl-delay), and Retry-After (seconds,
HTTP date, cap and total budget).

    python3 tests/crawl_polite.py [path/to/fcb]"""
import atexit, email.utils, gzip, json, os, signal, subprocess, sys, threading, tempfile, shutil, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FCB = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.abspath("fcb")
LOG = []          # (time, path)
ACTIVE = [0, 0]   # current, max
LOCK = threading.Lock()
CFG = {"robots": "User-agent: *\nDisallow: /private\n", "slow": 0.0, "retry_once": set(), "retried": set(),
       "always_429": set(), "retry_after": "1", "date_retry": set(),
       "robots_status": 200, "robots_redirect": "", "sitemap_retry": False, "sitemap_retried": False, "sitemap_404": False,
       "fail_flaky": False}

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
            if self.path == "/robots.txt":
                if CFG["robots_redirect"]:
                    self.send_response(302); self.send_header("Location", CFG["robots_redirect"]); self.send_header("Content-Length", "0"); self.end_headers(); return
                if CFG["robots_status"] != 200: return self.send(CFG["robots_status"], "", "text/plain")
                return self.send(200, CFG["robots"].replace("{port}", str(port)), "text/plain")
            if self.path == "/sitemap.xml":
                if CFG["sitemap_404"]: return self.send(404, "no", "text/plain")
                return self.send(200, '<?xml version="1.0"?><urlset>' + "".join(f"<url><loc>http://127.0.0.1:{port}{p}</loc></url>" for p in ["/guide/a", "/map/sitemap-only"]) + "</urlset>", "application/xml")
            if self.path == "/sitemap_index.xml": return self.send(200, f"<sitemapindex><sitemap><loc>http://127.0.0.1:{port}/sub.xml</loc></sitemap></sitemapindex>", "application/xml")
            if self.path == "/sub.xml": return self.send(200, f"<urlset><url><loc>http://127.0.0.1:{port}/sub/page</loc></url></urlset>", "application/xml")
            if self.path == "/sub/page": return self.send(200, page("In sub", []), "text/html")
            if self.path == "/sitemap_gz.xml": return self.send(200, f"<sitemapindex><sitemap><loc>http://127.0.0.1:{port}/sub.xml.gz</loc></sitemap></sitemapindex>", "application/xml")
            if self.path == "/sub.xml.gz": return self.send(200, gzip.compress(f"<urlset><url><loc>http://127.0.0.1:{port}/map/in-gzip</loc></url></urlset>".encode()), "application/gzip")
            if self.path == "/map/in-gzip": return self.send(200, page("In gzip", []), "text/html")
            if self.path == "/sitemap_retry.xml":
                if CFG["sitemap_retry"] and not CFG["sitemap_retried"]:
                    CFG["sitemap_retried"] = True
                    self.send_response(429); self.send_header("Retry-After", "1"); self.send_header("Content-Length", "0"); self.end_headers(); return
                return self.send(200, f"<urlset><url><loc>http://127.0.0.1:{port}/from-retry</loc></url></urlset>", "application/xml")
            if self.path == "/from-retry": return self.send(200, page("From retry", []), "text/html")
            if self.path == "/sitemap_huge.xml": return self.send(200, f"<sitemapindex><sitemap><loc>http://127.0.0.1:{port}/huge1.xml</loc></sitemap><sitemap><loc>http://127.0.0.1:{port}/small.xml</loc></sitemap></sitemapindex>", "application/xml")
            if self.path == "/huge1.xml":
                return self.send(200, "<urlset>" + "".join(f"<url><loc>http://127.0.0.1:{port}/unwanted/{i}</loc></url>" for i in range(600)) + "</urlset>", "application/xml")
            if self.path == "/small.xml": return self.send(200, f"<urlset><url><loc>http://127.0.0.1:{port}/desired/one</loc></url></urlset>", "application/xml")
            if self.path == "/desired/one": return self.send(200, page("Desired", []), "text/html")
            if self.path == "/go":
                self.send_response(302); self.send_header("Location", BASE2 + "/admin"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if self.path == "/to-private":
                self.send_response(302); self.send_header("Location", "/private/p"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if self.path == "/start-redirect":
                self.send_response(302); self.send_header("Location", "/welcome"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if self.path == "/forbid-html":
                if "markdown" in (self.headers.get("Accept") or ""):
                    return self.send(403, "no", "text/plain")
                return self.send(200, page("Forbidden HTML", []), "text/html")
            if self.path == "/flaky" and CFG["fail_flaky"]: return self.send(500, "no", "text/plain")
            if self.path == "/always-500": return self.send(500, "no", "text/plain")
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

LOG2 = []
class H2(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        with LOCK: LOG2.append(self.path)
        if self.path == "/robots.txt": return self.send(200, "User-agent: *\nDisallow: /secret\n", "text/plain")
        if self.path == "/admin": return self.send(200, page("Admin", []), "text/html")
        if self.path == "/other": return self.send(200, page("Other", []), "text/html")
        self.send(404, "no", "text/plain")
    def send(self, code, body, ctype):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
srv2 = ThreadingHTTPServer(("127.0.0.1", 0), H2); PORT2 = srv2.server_address[1]
threading.Thread(target=srv2.serve_forever, daemon=True).start()
BASE2 = f"http://127.0.0.1:{PORT2}"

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
def fname(url, n):
    u = url[8:] if url.startswith("https://") else url[7:] if url.startswith("http://") else url
    slug = "".join(c if (c.isalnum() and ord(c) < 128) or c in ".-" else "_" for c in u)
    body = slug.strip("_")[:120]
    return f"{n:04d}-{body}.md"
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


SITE["/links-other-port"] = page("Other port link", [BASE2 + "/other"])
SITE["/sitemap-only-page"] = page("Only sitemap", [])
SITE["/flaky-start"] = page("Flaky start", ["/flaky"])
SITE["/flaky"] = page("Flaky", ["/flaky/child"])
SITE["/flaky/child"] = page("Flaky child", [])
SITE["/errors-start"] = page("Errors", ["/always-500"])
SITE["/welcome"] = page("Welcome", ["/guide/a", "/news/x"])
SITE["/"] = page("Home", ["/guide/a", "/guide/b", "/news/x", "/private/p"])

print("URL filters, sitemaps and map")
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50", "--include-glob", "/guide/*"])
p = pages_only()
check("--include-glob keeps to /guide/* (and the start page)", set(p) == {"/", "/guide/a", "/guide/b", "/guide/a1", "/guide/a2", "/guide/b1"}, sorted(set(p)))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50", "--exclude-glob", "/guide/a*", "--exclude-glob", "*/news/*"])
p = pages_only()
check("--exclude-glob drops what matches, several times over", not any(x.startswith("/guide/a") or x.startswith("/news") for x in p) and "/guide/b" in p, sorted(set(p)))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50", "--include-glob", "/guide/*", "--exclude-glob", "/guide/b*"])
check("exclude wins over include", set(pages_only()) == {"/", "/guide/a", "/guide/a1", "/guide/a2"}, sorted(set(pages_only())))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50", "--include-glob", "HTTP://127.0.0.1:" + str(PORT) + "/guide/*"])
check("a pattern starting HTTP:// in capitals matches the whole URL", any(x.startswith("/guide/") for x in pages_only()) and "/news/x" not in pages_only(), sorted(set(pages_only())))
r, _ = run(["crawl", BASE + "/", "--include", "/guide/*"])
check("--include (Local's regex flag) is not quietly reused as a glob", r.returncode == 2 and "unknown flag" in r.stderr, r.stderr[:200])
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50"])
check("a URL only in sitemap.xml is crawled", "/map/sitemap-only" in pages_only(), sorted(set(pages_only())))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50", "--no-sitemap"])
check("--no-sitemap skips them", "/map/sitemap-only" not in pages_only() and "/sitemap.xml" not in fetched(), sorted(set(fetched())))
CFG["robots"] = f"User-agent: *\nDisallow: /private\nSitemap: {BASE}/sitemap_gz.xml\n"
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50"])
check("a sitemap index and a .xml.gz it names are read", "/map/in-gzip" in pages_only(), sorted(set(pages_only())))
CFG["robots"] = "User-agent: *\nDisallow: /private\n"
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50", "--max-depth", "0"])
check("--max-depth 0 does not crawl a sitemap's URLs", pages_only() == ["/"], sorted(set(pages_only())))
CFG["robots"] = f"User-agent: *\nDisallow: /private\nSitemap: {BASE}/sitemap_huge.xml\n"
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "100", "--include-glob", "/desired/*"])
check("unwanted sitemap URLs do not spend the sitemap cap", "/desired/one" in pages_only(), sorted(set(pages_only())))
CFG["robots"] = "User-agent: *\nDisallow: /private\n"
r, _ = run(["map", BASE + "/", "--limit", "100"])
check("map lists sitemap URLs and robots-disallowed links by default (as 0.3.x)", "/map/sitemap-only" in r.stdout and "/guide/b" in r.stdout and "/private/p" in r.stdout, r.stdout[:400])
r, _ = run(["map", BASE + "/", "--limit", "100", "--respect-robots"])
check("map --respect-robots hides robots-disallowed URLs", "/private/p" not in r.stdout and "/guide/b" in r.stdout, r.stdout[:300])
r, _ = run(["map", BASE + "/", "--limit", "100", "--ignore-robots", "--no-sitemap"])
check("map --ignore-robots --no-sitemap does not ask for robots.txt or sitemaps", "/robots.txt" not in fetched() and "/sitemap.xml" not in fetched() and "/private/p" in r.stdout, fetched()[:5])
CFG["robots"] = "User-agent: *\nDisallow: /\n"
r, _ = run(["map", BASE + "/", "--limit", "100"])
links = json.loads(r.stdout)["links"]
check("map default fetches the start page and lists links despite Disallow: /", BASE + "/" in links and any(x.endswith("/guide/a") for x in links) and "/robots.txt" in fetched(), (links[:5], fetched()[:5]))
r, _ = run(["map", BASE + "/", "--limit", "100", "--respect-robots"])
check("map --respect-robots blocks the start page and lists nothing", json.loads(r.stdout)["links"] == [] and "/" not in fetched(), (r.stdout[:200], fetched()[:5]))
CFG["robots"] = "User-agent: *\nDisallow: /private\n"
r, _ = run(["map", BASE + "/to-private", "--limit", "10", "--no-sitemap"])
check("map default follows a redirect to a robots-disallowed path", "/private/p" in r.stdout, r.stdout[:200])
r, _ = run(["map", BASE + "/to-private", "--limit", "10", "--no-sitemap", "--respect-robots"])
check("map --respect-robots checks a redirect destination against robots.txt", "/private/p" not in r.stdout, r.stdout[:200])
r, _ = run(["map", BASE + "/", "--limit", "100", "--include-glob", "/guide/*"])
check("map --include-glob filters the list", "/guide/a" in r.stdout and "/news/x" not in r.stdout and "/private/p" not in r.stdout, r.stdout[:300])
r, _ = run(["map", BASE + "/", "--limit", "100", "--exclude-glob", "/guide/*"])
check("map --exclude-glob filters the list", "/guide/a" not in r.stdout and "/news/x" in r.stdout, r.stdout[:300])
r, _ = run(["map", BASE + "/links-other-port", "--limit", "100"])
check("map drops links to another port of the same host", BASE2 not in r.stdout, r.stdout[:300])
LOG2.clear()
r, _ = run(["crawl", BASE + "/links-other-port", "--delay", "0", "--entire-domain", "--limit", "10"])
check("crawl does not follow a link to another port of the same host", LOG2 == [] and "/other" not in pages_only(), LOG2)
LOG2.clear()
CFG["robots"] = f"User-agent: *\nDisallow: /private\nSitemap: {BASE2}/sitemap.xml\n"
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "5"])
check("a sitemap on another port of the same host is not fetched", LOG2 == [], LOG2)
CFG["robots"] = "User-agent: *\nDisallow: /private\n"
LOG2.clear()
r, _ = run(["map", BASE + "/go", "--limit", "10"])
check("map does not follow a redirect to another origin/port", LOG2 == [] and "/admin" not in r.stdout, LOG2)
LOG2.clear()
CFG["robots_redirect"] = BASE2 + "/robots.txt"
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--limit", "2"])
check("a robots.txt that redirects across origins is not followed (and the site is left alone)", LOG2 == [] and "/" not in pages_only() and '"total":0' in r.stdout, (LOG2, fetched(), r.stdout[:200]))
CFG["robots_redirect"] = ""
for st in (500, 429):
    CFG["robots_status"] = st
    r, _ = run(["crawl", BASE + "/", "--delay", "0", "--limit", "2"])
    check(f"robots.txt {st} denies the site instead of allowing everything", "/" not in pages_only() and '"total":0' in r.stdout and "/sitemap.xml" not in fetched(), (fetched(), r.stdout[:200]))
    r, _ = run(["map", BASE + "/", "--limit", "10"])
    check(f"robots.txt {st}: map asks for no sitemap and lists nothing", json.loads(r.stdout)["links"] == [] and "/sitemap.xml" not in fetched(), (fetched(), r.stdout[:200]))
CFG["robots_status"] = 404
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--limit", "2"])
check("robots.txt 404 allows everything", "/" in pages_only(), fetched()[:3])
CFG["robots_status"] = 200
CFG["robots"] = f"User-agent: *\nDisallow: /private\nSitemap: {BASE}/sitemap_retry.xml\n"
CFG["sitemap_retry"] = True; CFG["sitemap_retried"] = False
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "5"])
check("a sitemap 429 with Retry-After is waited out once", "/from-retry" in pages_only() and el > 0.9, (el, fetched()))
CFG["sitemap_retry"] = False
CFG["robots"] = "User-agent: *\nDisallow: /private\n"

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

print("output directory, journal and resume")
def tdir():
    d = tempfile.mkdtemp(prefix="fcb-crawl-"); atexit.register(shutil.rmtree, d, True); return d
def md_files(d): return sorted(f for f in os.listdir(d) if f.endswith(".md"))
def journal_records(d):
    p = os.path.join(d, ".fcb-crawl.jsonl")
    out = []
    for l in open(p, encoding="utf-8", errors="replace").read().split("\n"):
        if not l.strip(): continue
        try: out.append(json.loads(l))
        except Exception: pass
    return out

out1 = tdir()
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "3", "--out", out1])
files1 = md_files(out1)
check("--out writes pages and a journal", r.returncode == 0 and len(files1) == 3 and os.path.exists(os.path.join(out1, ".fcb-crawl.jsonl")) and len([l for l in r.stdout.splitlines() if l.strip()]) == 3, (r.returncode, files1, r.stderr[:200]))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "3", "--out", out1])
files1b = md_files(out1)
check("the same command in the same directory starts again without --resume", r.returncode == 0 and files1b == files1 and sum(1 for x in journal_records(out1) if x.get("k") == "hdr") == 1, (r.returncode, files1b, r.stderr[:200]))
r, _ = run(["crawl", BASE + "/guide/a", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "3", "--out", out1, "--resume"])
check("a journal of another crawl is refused", r.returncode == 2 and "different crawl" in r.stderr, r.stderr[:200])
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "3", "--out", out1, "--resume", "--include-glob", "/guide/*"])
check("a journal from another filter set is refused", r.returncode == 2 and "different crawl" in r.stderr, r.stderr[:200])
outp = tdir()
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "3", "--out", outp])
first_urls = set(pages_only()); first_files = md_files(outp)
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "7", "--out", outp, "--resume"])
second_urls = set(pages_only()); files2 = md_files(outp)
check("--resume does not fetch a finished page again", not (first_urls & second_urls), f"first={first_urls} second={second_urls}")
check("--resume carries on to the new limit, keeping the first names", len(files2) == 7 and files2[:3] == first_files and "3 already done" in r.stderr, f"{files2} {r.stderr[:200]}")
lines = [l for l in r.stdout.splitlines() if l.strip()]
check("the index it prints lists all 7 pages once", len(lines) == 7 and len({l.split('\t')[1] for l in lines}) == 7, lines)
r, _ = run(["crawl", BASE + "/", "--resume"])
check("--resume without --out says what it needs", r.returncode == 2 and "--out" in r.stderr, r.stderr[:200])
r, _ = run(["crawl", BASE + "/", "--out", tdir(), "--resume"])
check("--resume with nothing to resume says so", r.returncode == 2 and "nothing to resume" in r.stderr, r.stderr[:200])
outn = os.path.join(tdir(), "newdir")
r, _ = run(["crawl", "not-a-url", "--out", outn])
check("an invalid URL is fatal and leaves no journal or directory", r.returncode == 2 and "bad url" in r.stderr and not os.path.exists(os.path.join(outn, ".fcb-crawl.jsonl")) and not os.path.exists(outn), (r.returncode, r.stderr[:200]))

# deterministic numbering between two fresh runs
outa, outb = tdir(), tdir()
run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "5", "--out", outa])
run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "5", "--out", outb])
check("file numbering is deterministic across executions", md_files(outa) == md_files(outb), (md_files(outa), md_files(outb)))

def file_urls(d):
    out = {}
    for f in md_files(d):
        lines = open(os.path.join(d, f), encoding="utf-8", errors="replace").read().splitlines()
        if len(lines) > 1 and lines[1].startswith("url: "): out[json.loads(lines[1][5:])] = f
    return out

# concurrent crawls at depth 2+ give the same URL -> file mapping every time
maps = []
for _ in range(6):
    dc = tdir()
    run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "20", "--concurrency", "8", "--per-domain", "8", "--out", dc])
    maps.append(file_urls(dc))
check("concurrent crawl at depth 2+ maps each URL to the same file every run", len(maps[0]) == 8 and any(u.endswith("/guide/a1") for u in maps[0]) and all(x == maps[0] for x in maps), [sorted(x.items()) for x in maps[:2]])

# --resume recognizes a canonically equivalent start URL (with and without the final /)
for first, second in ((BASE, BASE + "/"), (BASE + "/", BASE)):
    ds = tdir()
    r1, _ = run(["crawl", first, "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "3", "--out", ds])
    files1 = md_files(ds)
    r2, _ = run(["crawl", second, "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "5", "--out", ds, "--resume"])
    recs = journal_records(ds)
    roots = [x for x in recs if x.get("k") == "page" and x.get("url") in (BASE, BASE + "/")]
    check("--resume does not refetch the start page for a canonically equal URL", r2.returncode == 0 and len(roots) == 1 and "/" not in pages_only() and len(md_files(ds)) == 5 and all(f in md_files(ds) for f in files1), (first, second, r2.returncode, LOG, page_urls := [x.get("url") for x in recs if x.get("k") == "page"], r2.stderr[:200]))

# the start page's redirect destination keeps its depth 0 exemption across fresh runs and --resume
for label, fargs in (("--include-glob", ["--include-glob", "/guide/*"]), ("--exclude-glob", ["--exclude-glob", "/welcome", "--exclude-glob", "/news/*"])):
    dr = tdir()
    args = ["crawl", BASE + "/start-redirect", "--delay", "0", "--entire-domain", "--no-sitemap", *fargs, "--out", dr]
    r1, _ = run(args + ["--limit", "1"])
    files1 = md_files(dr)
    LOG.clear()
    r2, _ = run(args + ["--limit", "2", "--resume"])
    out2 = r2.stdout
    check(f"a start redirect destination is exempt from {label} when fresh and when resumed",
          r1.returncode == 0 and len(files1) == 1 and "welcome" in files1[0]
          and r2.returncode == 0 and "/start-redirect" not in pages_only() and "/welcome" not in pages_only()
          and "/guide/a" in pages_only() and "/news/x" not in pages_only()
          and len(md_files(dr)) == 2 and all(f in md_files(dr) for f in files1)
          and "Welcome" in out2 and "Guide A" in out2 and "News X" not in out2,
          (label, r1.returncode, files1, r2.returncode, pages_only(), md_files(dr), out2[:300], r2.stderr[:200]))

# a tampered err record cannot smuggle a deeper URL past --max-depth 0
outt = tdir()
run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "1", "--max-depth", "0", "--out", outt])
jpt = os.path.join(outt, ".fcb-crawl.jsonl")
with open(jpt, "a") as f:
    f.write(json.dumps({"k": "err", "url": BASE + "/deep/page", "msg": "x"}) + "\n")
    f.write(json.dumps({"k": "err", "url": BASE + "/deep/page2", "depth": 0, "hops": 0, "msg": "x"}) + "\n")
    f.write(json.dumps({"k": "err", "url": BASE + "/deep/page3", "depth": "x", "hops": 1, "msg": "x"}) + "\n")
    f.write(json.dumps({"k": "err", "url": BASE + "/deep/page5", "depth": 0, "msg": "x"}) + "\n")
LOG.clear()
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "5", "--max-depth", "0", "--out", outt, "--resume"])
check("tampered err records need a valid depth (and hops when at depth 0)", r.returncode == 0 and not any("/deep/" in p for p in LOG), (r.returncode, LOG, r.stderr[:200]))

# the depth 0 filter exemption is not available to depth>0, missing hops, robots-disallowed or remote URLs
outx = tdir()
run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "1", "--include-glob", "/guide/*", "--out", outx])
jpx = os.path.join(outx, ".fcb-crawl.jsonl")
with open(jpx, "a") as f:
    f.write(json.dumps({"k": "err", "url": BASE + "/news/x", "depth": 0, "hops": 0, "msg": "x"}) + "\n")
    f.write(json.dumps({"k": "err", "url": BASE + "/news/y", "depth": 1, "hops": 0, "msg": "x"}) + "\n")
    f.write(json.dumps({"k": "err", "url": BASE + "/private/p", "depth": 0, "hops": 1, "msg": "x"}) + "\n")
    f.write(json.dumps({"k": "err", "url": BASE2 + "/other", "depth": 0, "hops": 1, "msg": "x"}) + "\n")
    f.write(json.dumps({"k": "hop", "url": BASE + "/start-redirect", "to": BASE + "/news/x", "key": BASE + "/news/x", "depth": 0, "hops": 0}) + "\n")
    f.write(json.dumps({"k": "err", "url": BASE + "/guide/a", "depth": 0, "hops": 1, "msg": "x"}) + "\n")
LOG.clear()
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "5", "--include-glob", "/guide/*", "--out", outx, "--resume"])
fetched_x = pages_only()
check("tampered journal: depth 0 exemption only for in-scope, robots-allowed, valid-hop URLs",
      r.returncode == 0 and "/guide/a" in fetched_x
      and not any(x in fetched_x for x in ("/news/x", "/news/y", "/private/p", "/other")),
      (r.returncode, fetched_x, r.stderr[:200]))

# forged err/hop records at depth 0 hops 1 cannot borrow the start redirect's exemptions
oute = tdir()
arge = ["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--include-glob", "/guide/*", "--out", oute]
run(arge + ["--limit", "1"])
with open(os.path.join(oute, ".fcb-crawl.jsonl"), "a") as f:
    f.write(json.dumps({"k": "err", "url": BASE + "/news/x", "depth": 0, "hops": 1, "msg": "x"}) + "\n")
LOG.clear()
r, _ = run(arge + ["--limit", "5", "--resume"])
check("tampered err at depth 0 hops 1 cannot bypass --include-glob",
      r.returncode == 0 and "/news/x" not in pages_only() and "/guide/a" in pages_only(),
      (r.returncode, pages_only(), r.stderr[:200]))

outd = tdir()
argd = ["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--max-depth", "0", "--out", outd]
run(argd + ["--limit", "1"])
with open(os.path.join(outd, ".fcb-crawl.jsonl"), "a") as f:
    f.write(json.dumps({"k": "err", "url": BASE + "/news/x", "depth": 0, "hops": 1, "msg": "x"}) + "\n")
LOG.clear()
r, _ = run(argd + ["--limit", "5", "--resume"])
check("tampered err at depth 0 hops 1 cannot bypass --max-depth 0",
      r.returncode == 0 and "/news/x" not in pages_only() and not any(p.startswith("/guide/") for p in pages_only()),
      (r.returncode, pages_only(), r.stderr[:200]))

outh = tdir()
argh = ["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--include-glob", "/guide/*", "--out", outh]
run(argh + ["--limit", "1"])
with open(os.path.join(outh, ".fcb-crawl.jsonl"), "a") as f:
    f.write(json.dumps({"k": "hop", "url": BASE + "/", "to": BASE + "/news/x", "key": BASE + "/news/x", "depth": 0, "hops": 1}) + "\n")
LOG.clear()
r, _ = run(argh + ["--limit", "5", "--resume"])
check("a forged hop from the start at depth 0 hops 1 cannot bypass --include-glob",
      r.returncode == 0 and "/news/x" not in pages_only() and "/guide/a" in pages_only(),
      (r.returncode, pages_only(), r.stderr[:200]))

# a resume interrupted after the start redirect hop, before its destination page was saved
dri = tdir()
argi = ["crawl", BASE + "/start-redirect", "--delay", "0", "--entire-domain", "--no-sitemap", "--include-glob", "/guide/*", "--out", dri]
run(argi + ["--limit", "1"])
jpi = os.path.join(dri, ".fcb-crawl.jsonl")
kept = [l for l in open(jpi, encoding="utf-8").read().splitlines()
        if l.strip() and json.loads(l).get("k") in ("hdr", "seed", "hop")]
open(jpi, "w").write("\n".join(kept) + "\n")
for f in md_files(dri): os.remove(os.path.join(dri, f))
LOG.clear()
r, _ = run(argi + ["--limit", "3", "--resume"])
check("a resume interrupted before saving the start redirect destination still completes the crawl",
      r.returncode == 0 and "/guide/a" in pages_only() and "/news/x" not in pages_only()
      and any("welcome" in f for f in md_files(dri)) and any("guide_a" in f for f in md_files(dri)),
      (r.returncode, pages_only(), md_files(dri), r.stderr[:200]))

# failed page is not marked done, and resume retries it and follows its links
outf = tdir()
CFG["fail_flaky"] = True
r, _ = run(["crawl", BASE + "/flaky-start", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "5", "--out", outf])
check("--out returns 1 on an error and shows the detail", r.returncode == 1 and "HTTP 500" in r.stderr and len(md_files(outf)) == 1, (r.returncode, r.stderr[:200], md_files(outf)))
not_done = any(x.get("k") == "page" and x.get("url", "").endswith("/flaky") for x in journal_records(outf))
check("a page that failed is not marked done in the journal", not not_done, journal_records(outf))
CFG["fail_flaky"] = False
r, _ = run(["crawl", BASE + "/flaky-start", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "5", "--out", outf, "--resume"])
check("--resume retries the failed page and recovers the links it discovers", r.returncode == 0 and "/flaky" in pages_only() and "/flaky/child" in pages_only() and len(md_files(outf)) == 3, (r.returncode, pages_only(), md_files(outf), r.stderr[:200]))

# two crawls in one directory: the second is refused while the first holds the lock
outl = tdir(); CFG["slow"] = 0.4
proc = subprocess.Popen([FCB, "crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "5", "--out", outl],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ, FIRECRAWL_CLOUD="off"))
for _ in range(500):
    if os.path.exists(os.path.join(outl, ".fcb-crawl.jsonl")): break
    time.sleep(0.01)
time.sleep(0.05)
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "1", "--out", outl], timeout=10)
check("a second crawl in the same directory is refused by the lock", r.returncode == 2 and "another crawl" in r.stderr, (r.returncode, r.stderr[:200]))
proc.send_signal(signal.SIGTERM); proc.wait(); CFG["slow"] = 0.0

# repeated SIGKILL and resume
outk = tdir(); CFG["slow"] = 0.12
for cycle in range(2):
    args = [FCB, "crawl", BASE + "/", "--delay", "80" if cycle == 0 else "40", "--entire-domain", "--no-sitemap", "--limit", "9", "--out", outk]
    if cycle: args.append("--resume")
    LOG.clear()
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ, FIRECRAWL_CLOUD="off"))
    target = 2 if cycle == 0 else 4
    for _ in range(1000):
        if len(md_files(outk)) >= target: break
        if proc.poll() is not None: break
        time.sleep(0.01)
    proc.send_signal(signal.SIGKILL); proc.wait()
done_before = sorted(md_files(outk))
done_urls = set()
for x in journal_records(outk):
    if x.get("k") == "page": done_urls.add(x.get("url", ""))
CFG["slow"] = 0.0
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "9", "--out", outk, "--resume"])
after = pages_only(); final = sorted(md_files(outk))
check("killed twice with SIGKILL, some pages were already saved", 2 <= len(done_before) < 8, done_before)
check("the resumed run finishes the crawl (the site has 8 pages open to it)", r.returncode == 0 and len(final) == 8 and not (done_urls & set(BASE + p for p in after)), (r.returncode, final, done_urls, after, r.stderr[:200]))

# a write failure halts the crawl, and workers waking from a pause do not fetch more
outh = tdir()
os.makedirs(os.path.join(outh, fname(BASE + "/", 1)))
r, _ = run(["crawl", BASE + "/", "--delay", "200", "--concurrency", "4", "--per-domain", "4", "--entire-domain", "--no-sitemap", "--limit", "5", "--out", outh])
check("a page write failure stops the crawl and returns 1", r.returncode == 1 and "cannot write" in r.stderr, (r.returncode, r.stderr[:300]))
check("no other page is fetched after the halt", not any(x in fetched() for x in ("/guide/a", "/guide/b", "/news/x")), fetched())
check("the failed page is not journalled as done", not any(x.get("k") == "page" for x in journal_records(outh)), journal_records(outh))

# a tampered or torn journal
outm = tdir()
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "1", "--out", outm])
jp = os.path.join(outm, ".fcb-crawl.jsonl")
LOG2.clear()
with open(jp, "a") as f:
    bad_name = fname(BASE + "/news/x", 50)
    f.write(json.dumps({"k": "seed", "keep": [BASE2 + "/other"], "blk": []}) + "\n")
    f.write(json.dumps({"k": "page", "url": BASE + "/news/x", "depth": 1, "title": "T\nINJECT", "file": bad_name, "keep": [], "blk": []}) + "\n")
    f.write(json.dumps({"k": "page", "url": BASE + "/guide/a", "depth": 1, "title": "evil", "file": "../evil.md", "keep": [], "blk": []}) + "\n")
    f.write(json.dumps({"k": "page", "url": BASE2 + "/other", "depth": 1, "title": "far", "file": fname(BASE2 + "/other", 60), "keep": [], "blk": []}) + "\n")
    f.write('{"k":"page"')
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "2", "--out", outm, "--resume"])
check("journal injection: out-of-scope seeds and pages are not fetched, torn lines are ignored", r.returncode == 0 and LOG2 == [] and BASE2 not in r.stdout, (r.returncode, LOG2, r.stdout[:400], r.stderr[:200]))
check("journal injection: page title is printed on one line and unsafe file names are refused", "\nINJECT" not in r.stdout and "T INJECT" in r.stdout and "../evil.md" not in r.stdout and not os.path.exists(os.path.join(os.path.dirname(outm), "evil.md")), r.stdout[:400])
outfpr = tdir()
run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "1", "--out", outfpr])
jp2 = os.path.join(outfpr, ".fcb-crawl.jsonl")
lines = open(jp2).read().split("\n")
hdr = json.loads(lines[0]); hdr["fp"] = "tampered"
lines[0] = json.dumps(hdr, separators=(",", ":"))
open(jp2, "w").write("\n".join(lines))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-sitemap", "--limit", "1", "--out", outfpr, "--resume"])
check("a journal with another fingerprint is refused", r.returncode == 2 and "different crawl" in r.stderr, r.stderr[:200])

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
