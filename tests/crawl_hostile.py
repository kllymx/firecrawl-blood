#!/usr/bin/env python3
"""crawl and map against sites written to misbehave: python3 tests/crawl_hostile.py ./fcb

Loopback only. Each case has its own site; cases run in parallel.
"""
import concurrent.futures, gzip, http.server, json, os, random, subprocess, sys, threading, time

FCB = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./fcb")
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("FCB_", "FIRECRAWL"))} | {"FIRECRAWL_CLOUD": "off"}
results, lock = [], threading.Lock()
def check(name, ok, got=""):
    with lock:
        results.append(bool(ok)); print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     got: {str(got)[:400]}"), flush=True)

class Site:
    def __init__(self, pages, delay=0):
        self.log, site = [], self
        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def do_GET(self):
                site.log.append(self.path); site.accept = self.headers["Accept"]; time.sleep(delay)
                p = pages(self.path) if callable(pages) else pages.get(self.path)
                st, h, b = p if isinstance(p, tuple) else (200, {}, p) if p is not None else (404, {}, "no")
                b = b if isinstance(b, bytes) else b.encode()
                h = {"Content-Type": "text/plain" if self.path == "/robots.txt" else "text/html; charset=utf-8", **h}
                self.send_response(st)
                for k, v in h.items(): self.send_header(k, v)
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); self.s.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.s.server_address[1]}"
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
def links(*to): return "<main><p>page</p>" + "".join(f'<a href="{x}">{i}</a>' for i, x in enumerate(to)) + "</main>"
def run(*a, timeout=25):
    try: return subprocess.run([FCB, *a], capture_output=True, encoding="utf-8", errors="replace", env=ENV, timeout=timeout)
    except subprocess.TimeoutExpired as e: return subprocess.CompletedProcess(a, "HUNG", "", "killed")
def crawl(s, *a, **k): return run("crawl", s.url + "/", *a, **k)

def robots(name, rules, link, allowed=False):
    s = Site({"/robots.txt": rules if isinstance(rules, bytes) else rules.encode(), "/": links(link)}); crawl(s)
    seen = [p for p in s.log if p not in ("/", "/robots.txt", "/sitemap.xml")]
    check(f"robots: {name}", bool(seen) == allowed, seen)
ROBOTS = [("the end of an anchored rule", "User-agent: *\nDisallow: /*.pdf$", "/x.pdf.y.pdf"), ("a Crawl-delay inside a list of agents", "User-agent: *\nCrawl-delay: 0.1\nUser-agent: other\nDisallow: /p", "/p"), ("a wildcard before the end", "User-agent: *\nDisallow: /blocked/*$", "/blocked/page"), ("an anchored rule stays anchored", "User-agent: *\nDisallow: /*/print$", "/a/print/b", True),
    ("a rule with a query", "User-agent: *\nDisallow: /search?q=", "/search?q=1"), ("a wildcard before a query", "User-agent: *\nDisallow: /*?session=", "/a?session=9"),
    ("a query that is not named", "User-agent: *\nDisallow: /search?q=", "/search?z=1", True), ("a byte-order mark", b"\xef\xbb\xbfUser-agent: *\nDisallow: /p", "/p"), ("CR line ends", "User-agent: *\rDisallow: /p\r", "/p"),
    ("a raw accent in the rule", "User-agent: *\nDisallow: /caf\u00e9", "/caf\u00e9"), ("lower-case escapes", "User-agent: *\nDisallow: /caf%C3%A9", "/caf%c3%a9"), ("a needless escape", "User-agent: *\nDisallow: /~u", "/%7Eu/a")]

def start_page():
    s = Site({"/robots.txt": "User-agent: *\nDisallow: /", "/": links("/a"), "/a": "<p>a</p>"}); r = crawl(s); j = json.loads(r.stdout)
    check("robots: the start page is asked about too", "/" not in s.log and j["total"] == 0 and j["robotsBlocked"] == [s.url + "/"], (s.log, r.stdout))
    r = crawl(s, "--ignore-robots", "--limit", "1"); check("robots: --ignore-robots fetches it", "/" in s.log and json.loads(r.stdout)["total"] == 1, (s.log, r.stdout))
def big_robots():
    s = Site({"/robots.txt": "User-agent: *\n" + "Disallow: /zz/*/x\n" * 200000, "/": links(*[f"/p{i}" for i in range(1000)]), "/p0": "<p>x</p>"}); t = time.time(); r = crawl(s, "--limit", "2")
    check("a robots.txt of 3.6 MB does not stall the crawl", r.returncode == 0 and time.time() - t < 15, (r.returncode, time.time() - t))
def chain():
    s = Site(lambda p: "" if p == "/robots.txt" else (302, {"Location": f"/r{int(p[2:] or 0) + 1 if p.startswith('/r') else 1}"}, "")); r = crawl(s, "--limit", "5", timeout=10)
    check("a redirect chain ends", r.returncode == 0 and len(s.log) < 30 and "redirects" in r.stdout, (r.returncode, len(s.log)))
def bare():
    s = Site({"/robots.txt": "User-agent: *\nDisallow: /docs\nAllow: /docs/\nDisallow: /*.json$", "/": links("/docs/", "/a.json/")}); crawl(s); check("robots: what is asked for is what was allowed", not [p for p in s.log if p in ("/docs", "/a.json")], s.log)
def flags():
    s = Site({"/": "<p>x</p>"}); check("--json is taken, as before", all(run(c, s.url + "/", "--json").returncode == 0 for c in ("scrape", "crawl", "map")))
def sitemap():
    other = Site({"/admin": "<p>no</p>"}); far = other.url.replace("127.0.0.1", "localhost")
    s = Site({"/robots.txt": f"User-agent: *\nDisallow: /none\nSitemap: {far}/admin\n", "/sitemap.xml": (302, {"Location": far + "/admin"}, ""), "/": "<p>x</p>"}); crawl(s); run("map", s.url + "/")
    s3 = Site(lambda p: {"/robots.txt": f"Sitemap: HTTP{s3.url[4:]}/upper.xml", "/": "<p>x</p>"}.get(p)); crawl(s3); check("a sitemap address in capitals is read", "/upper.xml" in s3.log, s3.log)
    s4 = Site(lambda p: {"/": "<p>x</p>", "/sitemap.xml": (302, {"Location": "/h1"}, ""), "/h9": f"<urlset><url><loc>{s4.url}/found</loc></url></urlset>"}.get(p) or ((302, {"Location": "/h%d" % (int(p[2:]) + 1)}, "") if p[:2] == "/h" else None))
    check("a sitemap nine redirects away is read", "/found" in run("map", s4.url + "/").stdout, s4.log)
    check("a sitemap cannot point the crawler at another host", other.log == [], other.log)
def neighbours():
    s = Site({"/": links("http://10.9.0.1/", "http://192.168.0.1/", "/a")}); r = run("map", s.url + "/"); check("map: other addresses are not the same site", "10.9" not in r.stdout and "192.168" not in r.stdout and "/a" in r.stdout, r.stdout)
def numbers():
    s = Site({"/": "<p>hello</p>"}); big = "18446744073709551615"
    r = [crawl(s, "--limit", big), run("map", s.url + "/", "--limit", big), run("scrape", s.url + "/", s.url + "/nothing", "--timeout", big)]
    check("huge numbers do not trap", all(x.returncode in (0, 1) for x in r), [(x.returncode, x.stderr[:80]) for x in r])
    r = [run("scrape", s.url + "/", "--timeout", "soon"), run("serve", "--port", "99127", timeout=3)]; check("numbers that make no sense are refused", all(x.returncode == 2 for x in r), [(x.returncode, x.stderr[:80]) for x in r])
def zero_timeout():
    s = Site({"/": "<p>slow</p>"}, delay=2)
    t0 = time.time(); r = run("scrape", s.url + "/", "--timeout", "0", timeout=5); dt = time.time() - t0
    c = crawl(s, "--timeout", "0", timeout=5)
    sv = run("serve", "--timeout", "0", timeout=5)
    check("--timeout 0 is refused before any request (and at once)", r.returncode == 2 and c.returncode == 2 and sv.returncode == 2 and "greater than 0" in r.stderr and dt < 1.0 and s.log == [], (r.returncode, c.returncode, sv.returncode, round(dt, 2), s.log, r.stderr[:150]))
def gz():
    page = gzip.compress(b"<main><p>hello</p></main>" * 50); H = {"Content-Encoding": "gzip"}
    s = Site({"/cut": (200, H, page[:-20]), "/bomb": (200, H, gzip.compress(b"a" * 100_000_000)), "/ok": (200, H, page), "/": links("/cut")})
    r = {p: run("scrape", s.url + p, "--markdown") for p in ("/cut", "/bomb", "/ok")}
    s2 = Site({"/": (200, {"Content-Encoding": "UTF-8"}, "<main><p>hello</p></main>"), "/plain": (200, {"Content-Encoding": "gzip"}, "<main><p>hello</p></main>"), "/br": (200, {"Content-Encoding": "br"}, b"\x0b\x02\x80hello\x03")}); a, b = run("scrape", s2.url + "/", "--markdown"), run("scrape", s2.url + "/br", "--markdown")
    c = run("scrape", s2.url + "/plain", "--markdown"); check("a plain body that claims to be gzip is read", "hello" in c.stdout, c.stderr)
    check("a coding that is no coding is ignored, a real one that was not asked for is an error", "hello" in a.stdout and b.returncode == 1, (a.stderr, b.stdout))
    check("a damaged or enormous gzip body is an error, not text", r["/cut"].returncode == 1 and r["/bomb"].returncode == 1 and "hello" in r["/ok"].stdout, {k: (v.returncode, v.stdout[:60]) for k, v in r.items()})
def accept():
    s = Site(lambda p: (404, {}, "no") if "markdown" in s.accept else {"/": "<main><p>hello</p><a href='/a'>a</a></main>", "/a": "<p>more</p>"}.get(p)); a, b, c = run("scrape", s.url + "/", "--markdown"), crawl(s), run("map", s.url + "/")
    check("a site that answers 404 to anyone who takes markdown is scraped, crawled and mapped", "hello" in a.stdout and '"total":2' in b.stdout and "/a" in c.stdout, (a.stdout, b.stdout, c.stdout))
def charsets():
    ja = "<title>阿部 寛</title><main><p>日本語のページ</p></main>"; kinds = {"/header": ("text/html; charset=Shift_JIS", ja.encode("cp932")), "/meta": ("text/html", b"<meta charset=euc-jp>" + ja.encode("euc-jp")), "/bom": ("text/html", ja.encode("utf-16")), "/utf8": ("text/html", ja.encode())}
    s = Site({p: (200, {"Content-Type": t}, b) for p, (t, b) in kinds.items()} | {"/": links(*kinds)}); r = {p: run("scrape", s.url + p).stdout for p in kinds}; c = crawl(s).stdout
    check("pages in other charsets are read", all("日本語のページ" in x and "阿部 寛" in x for x in r.values()) and c.count("日本語のページ") == len(kinds), (r, c))
def fuzz():
    r = random.Random(7); bad = []
    base = [b"User-agent: *\nDisallow: /a*b$\nSitemap: /s.xml\n", b"<urlset><url><loc>/x</loc></url><url><loc><![CDATA[/y?a=%zz]]></loc></url></urlset>", '<main><a href="/ñ?q=%C3">x</a><a href="//">y</a></main><title>é</title>'.encode()]
    def mutate(b):
        b = bytearray(b)
        for _ in range(r.randint(1, 6)):
            i = r.randrange(len(b)); k = r.randrange(4)
            if k == 0: b[i] = r.randrange(256)
            elif k == 1: del b[i:i + r.randint(1, 9)]
            elif k == 2: b[i:i] = r.choice([b"%", b"*", b"$", b"<", b">", b"\xff", b"\xc3", b"&#x110000;", b"9" * 25])
            else: b[i:i] = b[i:i + 20]
            if not b: b = bytearray(b"x")
        # Damaged addresses must not leave this machine: nothing here names a host.
        return bytes(b).replace(b"//", b"/")
    sets = [[mutate(x) for x in base] for _ in range(150)]
    def one(m):
        s = Site({"/robots.txt": m[0], "/sitemap.xml": (200, {"Content-Type": "application/xml"}, m[1]), "/": m[2]}); x = crawl(s, "--limit", "5"); s.s.shutdown()
        if x.returncode != 0: bad.append((x.returncode, x.stderr[:150], m))
    with concurrent.futures.ThreadPoolExecutor(6) as ex: list(ex.map(one, sets))
    check("150 damaged sites: no crash, no hang", not bad, bad[:2])

if __name__ == "__main__":
    jobs = [lambda a=a: robots(*a) for a in ROBOTS] + [start_page, big_robots, chain, bare, flags, sitemap, neighbours, numbers, zero_timeout, gz, accept, charsets, fuzz]
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        for f in [ex.submit(j) for j in jobs]:
            try: f.result()
            except Exception as e: check("case finished", False, repr(e))
    print(f"{sum(results)}/{len(results)} passed"); sys.exit(0 if all(results) else 1)
