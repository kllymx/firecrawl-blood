#!/usr/bin/env python3
"""Polite crawling against a local site that logs every request: pause between requests,
simultaneous connections, robots.txt (Disallow and Crawl-delay), include/exclude, sitemaps (plain,
index, gzip), Retry-After, and resuming an interrupted crawl without fetching a page twice.

    python3 tests/crawl_polite.py [path/to/fcb]"""
import atexit, gzip, os, shutil, signal, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FCB = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.abspath("fcb")
LOG = []          # (time, path)
ACTIVE = [0, 0]   # current, max
LOCK = threading.Lock()
CFG = {"robots": "User-agent: *\nDisallow: /private\n", "slow": 0.0, "retry_once": set(), "retried": set(), "page_delay": {}}

def page(title, links):
    body = "".join(f'<a href="{l}">{l}</a> ' for l in links)
    return f"<html><head><title>{title}</title></head><body><main><h1>{title}</h1><p>{'text of the page ' * 12}</p>{body}</main></body></html>"

SITE = {
    "/": page("Home", ["/guide/a", "/guide/b", "/news/x", "/private/p", "/doc/plan.pdf"]),
    "/guide/a": page("Guide A", ["/guide/a1", "/guide/a2", "/guide/b"]),
    "/guide/b": page("Guide B", ["/guide/b1", "/news/y"]),
    "/guide/a1": page("Guide A1", []), "/guide/a2": page("Guide A2", ["/guide/a1"]), "/guide/b1": page("Guide B1", []),
    "/news/x": page("News X", []), "/news/y": page("News Y", []),
    "/private/p": page("Private", []),
}
SITEMAP = ('<?xml version="1.0"?><urlset>' + "".join(f"<url><loc>http://127.0.0.1:{{port}}{p}</loc></url>" for p in ["/guide/a", "/map/sitemap-only"]) + "</urlset>")
SITE["/map/sitemap-only"] = page("Only in the sitemap", [])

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
            if self.path == "/sitemap.xml": return self.send(200, SITEMAP.replace("{port}", str(port)), "application/xml")
            if self.path == "/sitemap_index.xml": return self.send(200, f"<sitemapindex><sitemap><loc>http://127.0.0.1:{port}/sub.xml.gz</loc></sitemap></sitemapindex>", "application/xml")
            if self.path == "/sub.xml.gz":
                return self.send(200, gzip.compress(f"<urlset><url><loc>http://127.0.0.1:{port}/map/in-gzip</loc></url></urlset>".encode()), "application/gzip")
            if self.path == "/map/in-gzip": return self.send(200, page("In gzip", []), "text/html")
            if self.path == "/doc/plan.pdf":
                return self.send(200, open(os.path.join(os.path.dirname(FCB) if False else HERE, "mini.pdf"), "rb").read(), "application/pdf")
            if self.path in CFG["retry_once"] and self.path not in CFG["retried"]:
                CFG["retried"].add(self.path)
                self.send_response(429); self.send_header("Retry-After", "1"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if self.path in SITE: return self.send(200, SITE[self.path], "text/html")
            self.send(404, "no", "text/plain")
        finally:
            with LOCK: ACTIVE[0] -= 1
    def send(self, code, body, ctype):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

HERE = os.path.dirname(os.path.abspath(__file__))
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
def pages_only(): return [p for p in fetched() if p not in ("/robots.txt", "/sitemap.xml", "/sitemap_index.xml", "/sub.xml.gz")]

print("robots.txt and scope")
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--limit", "50"])
p = pages_only()
check("robots.txt is read first", fetched()[0] == "/robots.txt", fetched()[:2])
check("a Disallow'd path is never requested", not any(x.startswith("/private") for x in p), p)
check("the page it hid is reported as skipped by robots.txt", "/private/p" in r.stdout, r.stdout[-200:])
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--ignore-robots", "--limit", "50"])
check("--ignore-robots requests it", any(x.startswith("/private") for x in pages_only()))

print("include and exclude")
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--limit", "50", "--include", "/guide/*"])
p = pages_only()
check("--include keeps to /guide/* (and the start page)", set(p) == {"/", "/guide/a", "/guide/b", "/guide/a1", "/guide/a2", "/guide/b1"}, sorted(set(p)))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--limit", "50", "--exclude", "/guide/a*", "--exclude", "*/news/*"])
p = pages_only()
check("--exclude drops what matches, several times over", not any(x.startswith("/guide/a") or x.startswith("/news") for x in p) and "/guide/b" in p, sorted(set(p)))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--limit", "50", "--include", "/guide/*", "--exclude", "/guide/b*"])
check("exclude wins over include", set(pages_only()) == {"/", "/guide/a", "/guide/a1", "/guide/a2"}, sorted(set(pages_only())))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--limit", "50", "--include", "*.pdf"])
check("a PDF can be asked for by pattern and is converted", "/doc/plan.pdf" in pages_only() and "Places" in r.stdout, r.stdout[-300:])

print("sitemaps")
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--limit", "50"])
check("a URL only in sitemap.xml is crawled", "/map/sitemap-only" in pages_only(), sorted(set(pages_only())))
CFG["robots"] += "Sitemap: {port_url}/sitemap_index.xml\n".replace("{port_url}", BASE)
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--limit", "50"])
check("a sitemap index and a .xml.gz it names are read", "/map/in-gzip" in pages_only(), sorted(set(pages_only())))
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--limit", "50", "--no-sitemap"])
check("--no-sitemap skips them", "/map/sitemap-only" not in pages_only() and "/sitemap.xml" not in fetched(), sorted(set(fetched())))
CFG["robots"] = "User-agent: *\nDisallow: /private\n"
r, _ = run(["map", BASE + "/", "--limit", "100"])
check("map lists sitemap URLs and page links, without the robots-forbidden ones", "/map/sitemap-only" in r.stdout and "/guide/a1" not in r.stdout and "/private/p" not in r.stdout, r.stdout[:300])
r, _ = run(["map", BASE + "/", "--limit", "100", "--ignore-robots", "--include", "/guide/*"])
check("map --include / --ignore-robots", "/guide/a" in r.stdout and "/news" not in r.stdout, r.stdout[:300])

print("pace and connections")
CFG["slow"] = 0.05
r, el = run(["crawl", BASE + "/", "--delay", "300", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "6", "--concurrency", "8", "--per-domain", "8"])
ts = [t for t, pth in LOG if pth not in ("/robots.txt",)]
gaps = [b - a for a, b in zip(ts, ts[1:])]
check("--delay 300 spaces the starts of requests (min gap >= 0.24 s)", len(ts) >= 6 and min(gaps) >= 0.24, f"gaps={[round(g,2) for g in gaps]}")
CFG["slow"] = 0.4
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "9", "--concurrency", "8", "--per-domain", "2"])
check("--per-domain 2 never has more than 2 requests open", ACTIVE[1] <= 2, f"max={ACTIVE[1]}")
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "9", "--concurrency", "8", "--per-domain", "8"])
check("with --per-domain 8 it does go parallel (sanity check of the measurement)", ACTIVE[1] >= 3, f"max={ACTIVE[1]}")
CFG["slow"] = 0.0
CFG["robots"] = "User-agent: *\nCrawl-delay: 2\n"
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "3"])
ts = [t for t, pth in LOG if pth != "/robots.txt"]
check("robots.txt Crawl-delay: 2 is honoured over --delay 0", len(ts) >= 3 and min(b - a for a, b in zip(ts, ts[1:])) >= 1.9 and "asks for a 2000 ms pause" in r.stderr, f"{[round(b-a,2) for a,b in zip(ts,ts[1:])]} {r.stderr[:200]}")
CFG["robots"] = "User-agent: *\nDisallow: /private\n"
CFG["robots"] = f"User-agent: *\nCrawl-delay: 0.4\nSitemap: {BASE}/sitemap_index.xml\n"
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--limit", "3"])
ts = [t for t, _ in LOG]; check("Crawl-delay may have decimals, and sitemaps are paced too", "/sitemap_index.xml" in fetched() and min(b - a for a, b in zip(ts, ts[1:])) > 0.33, [round(b - a, 2) for a, b in zip(ts, ts[1:])])
CFG["robots"] = "User-agent: *\nDisallow: /private\n"
CFG["retry_once"] = {"/guide/a"}; CFG["retried"] = set()
r, el = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "3"])
check("429 with Retry-After: 1 is waited out and retried once", fetched().count("/guide/a") == 2 and "/guide/a" in r.stdout, f"{fetched()} {r.stdout[:100]}")
ts = [t for t, pth in LOG]; at = [i for i, (_, pth) in enumerate(LOG) if pth == "/guide/a"]
check("Retry-After holds the whole crawl back", len(at) == 2 and at[1] - at[0] <= 2 and ts[at[1]] - ts[at[0]] > 0.9, LOG)
CFG["retry_once"] = set()

print("resume")
out = tempfile.mkdtemp(prefix="fcb-crawl-"); atexit.register(shutil.rmtree, out, True)
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "3", "--out", out])
first = pages_only()
files1 = sorted(f for f in os.listdir(out) if f.endswith(".md"))
check("--out writes pages as they finish, plus a journal", len(files1) == 3 and os.path.exists(f"{out}/.fcb-crawl.jsonl"), files1)
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "3", "--out", out])
check("a second run into the same directory is refused unless --resume", r.returncode == 2 and "--resume" in r.stderr, r.stderr[:200])
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "7", "--out", out, "--resume"])
second = pages_only()
files2 = sorted(f for f in os.listdir(out) if f.endswith(".md"))
check("--resume does not fetch a finished page again", not (set(first) & set(second)) , f"first={first} second={second}")
check("--resume carries on to the new limit, numbering on from the first run", len(files2) == 7 and files2[:3] == files1 and "3 already done" in r.stderr, f"{files2} {r.stderr[:200]}")
lines = [l for l in r.stdout.splitlines() if l.strip()]
check("the index it prints lists all 7 pages once", len(lines) == 7 and len({l.split('\t')[1] for l in lines}) == 7, lines)
r, _ = run(["crawl", BASE + "/otra-parte", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "7", "--out", out, "--resume"])
check("a journal of another crawl is refused", r.returncode == 2 and "different crawl" in r.stderr, r.stderr[:200])
r, _ = run(["crawl", BASE + "/", "--out", tempfile.mkdtemp(), "--resume"])
check("--resume with nothing to resume says so", r.returncode == 2 and "nothing to resume" in r.stderr, r.stderr[:200])

print("an interrupted crawl")
out2 = tempfile.mkdtemp(prefix="fcb-crawl-"); atexit.register(shutil.rmtree, out2, True)
CFG["slow"] = 0.15
LOG.clear()
proc = subprocess.Popen([FCB, "crawl", BASE + "/", "--delay", "100", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "9", "--out", out2],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ, FIRECRAWL_CLOUD="off"))
for _ in range(500):
    if len([f for f in os.listdir(out2) if f.endswith(".md")]) >= 3: break
    time.sleep(0.01)
proc.send_signal(signal.SIGKILL); proc.wait()
done_before = sorted(f for f in os.listdir(out2) if f.endswith(".md"))
seen_before = set(pages_only())
CFG["slow"] = 0.0
r, _ = run(["crawl", BASE + "/", "--delay", "0", "--entire-domain", "--no-pdf", "--no-sitemap", "--limit", "9", "--out", out2, "--resume"])
after = pages_only()
final = sorted(f for f in os.listdir(out2) if f.endswith(".md"))
check("killed with SIGKILL mid-crawl, some pages were already saved", proc.returncode == -9 and 3 <= len(done_before) < 8, (proc.returncode, done_before))
check("the resumed run finishes the crawl (the site has 8 pages open to it)", len(final) == 8, final)
urls_done = set()
for f in done_before:
    head = open(f"{out2}/{f}").read().split("\n")[1]
    urls_done.add(head.split('"')[1].replace(BASE, ""))
check("pages saved before the kill are not fetched again", not (urls_done & set(after)), f"{urls_done & set(after)}")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
