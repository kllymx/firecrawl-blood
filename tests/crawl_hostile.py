#!/usr/bin/env python3
"""crawl and map against sites and journals written to misbehave: python3 tests/crawl_hostile.py ./fcb

Loopback only. Each case has its own site; cases run in parallel.
"""
import atexit, concurrent.futures, gzip, http.server, json, os, random, shutil, subprocess, sys, tempfile, threading, time

FCB = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./fcb")
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("FCB_", "FIRECRAWL"))} | {"FIRECRAWL_CLOUD": "off"}
results, lock = [], threading.Lock()
def check(name, ok, got=""):
    with lock:
        results.append(bool(ok)); print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     got: {str(got)[:400]}"), flush=True)
def scratch():
    d = tempfile.mkdtemp(prefix="fcb-test-"); atexit.register(shutil.rmtree, d, True); return d

class Site:
    def __init__(self, pages, delay=0):
        self.log, site = [], self
        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def do_GET(self):
                site.log.append(self.path); time.sleep(delay)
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
    try: return subprocess.run([FCB, *a], capture_output=True, text=True, errors="replace", env=ENV, timeout=timeout)
    except subprocess.TimeoutExpired as e: return subprocess.CompletedProcess(a, "HUNG", "", "killed")
def crawl(s, *a, **k): return run("crawl", s.url + "/", "--delay", "0", *a, **k)

def robots(name, rules, link, allowed=False):
    s = Site({"/robots.txt": rules if isinstance(rules, bytes) else rules.encode(), "/": links(link)}); crawl(s, "--no-sitemap")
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
def huge_delay():
    s = Site({"/robots.txt": "User-agent: *\nCrawl-delay: 18446744073709552", "/": "<p>hello</p>"}); r = run("crawl", s.url + "/", "--no-sitemap", "--limit", "1")
    check("a huge Crawl-delay is cut to 30 s", r.returncode == 0 and "30000 ms" in r.stderr, (r.returncode, r.stderr))
def big_robots():
    s = Site({"/robots.txt": "User-agent: *\n" + "Disallow: /zz/*/x\n" * 200000, "/": links(*[f"/p{i}" for i in range(1000)]), "/p0": "<p>x</p>"}); t = time.time(); r = crawl(s, "--no-sitemap", "--limit", "2")
    check("a robots.txt of 3.6 MB does not stall the crawl", r.returncode == 0 and time.time() - t < 15, (r.returncode, time.time() - t))
def chain():
    s = Site(lambda p: "" if p == "/robots.txt" else (302, {"Location": f"/r{int(p[2:] or 0) + 1 if p.startswith('/r') else 1}"}, "")); r = crawl(s, "--no-sitemap", "--limit", "5", timeout=10)
    check("a redirect chain ends", r.returncode == 0 and len(s.log) < 30 and "redirects" in r.stdout, (r.returncode, len(s.log)))
def bare():
    s = Site({"/robots.txt": "User-agent: *\nDisallow: /docs\nAllow: /docs/\nDisallow: /*.json$", "/": links("/docs/", "/a.json/")}); crawl(s); check("robots: what is asked for is what was allowed", not [p for p in s.log if p in ("/docs", "/a.json")], s.log)
def flags():
    s = Site({"/": "<p>x</p>"}); check("--json is taken, as before", all(run(c, s.url + "/", "--json").returncode == 0 for c in ("scrape", "crawl", "map")))
def wanted():
    s = Site(lambda p: {"/": "<p>x</p>", "/sitemap.xml": "<urlset>" + "".join(f"<url><loc>{s.url}/{w}/{i}</loc></url>" for w, n in (("blog", 60), ("docs", 5)) for i in range(n)) + "</urlset>"}.get(p, "<p>x</p>"))
    r = run("map", s.url + "/", "--include", "/docs/*", "--limit", "10"); check("map: a filter looks past the start of the sitemap", len(json.loads(r.stdout)["links"]) == 5, r.stdout)
    r = crawl(s, "--include", "/docs/*", "--limit", "10"); check("crawl: a filter looks past the start of the sitemap", json.loads(r.stdout)["total"] == 6, r.stdout[:200])
def slashes():
    s = Site({"/": links("/private/", "/guide/"), "/private": (301, {"Location": "/private/"}, ""), "/private/": "<p>no</p>", "/guide": (301, {"Location": "/guide/"}, ""), "/guide/": "<p>g</p>"})
    crawl(s, "--no-sitemap", "--exclude", "/private/*"); check("--exclude covers the directory itself", not [p for p in s.log if "private" in p] and "/guide/" in s.log, s.log)
    s = Site({"/": (302, {"Location": "/en/"}, ""), "/en/": links("/en/blog/1", "/en/x"), "/en/blog/1": "<p>b</p>", "/en/x": "<p>x</p>"})
    r = crawl(s, "--no-sitemap", "--include", "/en/blog/*"); check("the filters are not for where the start page redirects", json.loads(r.stdout)["total"] == 2 and "/en/x" not in s.log, (s.log, r.stdout[:200]))
def stale():
    s = Site(lambda p: {"/": "<p>x</p>", "/sitemap.xml": "<urlset>" + "".join(f"<url><loc>{s.url}/dead{i}</loc></url>" for i in range(2000)) + "</urlset>"}.get(p)); d = scratch(); crawl(s, "--limit", "5", "--out", d); n = len(s.log); crawl(s, "--limit", "5", "--out", d, "--resume")
    check("--limit bounds the requests that a stale sitemap can cause", n < 40 and len(s.log) < 80, (n, len(s.log)))
    s = Site(lambda p: {"/": links(*[f"/new{i}" for i in range(6)]), "/sitemap.xml": "<urlset>" + "".join(f"<url><loc>{s.url}/{w}{i}</loc></url>" for w, n in (("dead", 30), ("new", 6)) for i in range(n)) + "</urlset>"}.get(p) or ("<p>n</p>" if p[:4] == "/new" else None))
    d = scratch(); crawl(s, "--limit", "1", "--out", d); r = crawl(s, "--limit", "6", "--out", d, "--resume"); check("--resume keeps a page that is linked and far down the sitemap", r.stderr.startswith("6 pages"), r.stderr)
def mapped():
    s = Site({"/robots.txt": "User-agent: *\nDisallow: /secret", "/": (302, {"Location": "/secret/x"}, ""), "/secret/x": links("/a"), "/b": links("/c")}); r = run("map", s.url + "/")
    check("map: robots.txt covers where the start page redirects", "/secret/x" not in s.log and json.loads(r.stdout)["links"] == [], (s.log, r.stdout))
    check("map: a start page that is allowed is read", "/c" in run("map", s.url + "/b").stdout and "/secret/x" not in s.log); run("map", s.url + "/secret/x"); check("map: a start page that is not allowed is not fetched", "/secret/x" not in s.log, s.log)
def edited():
    s = Site({"/": links("/a"), "/a": "<p>a</p>"}); d = scratch(); out = d + "/x/out"; crawl(s, "--no-sitemap", "--limit", "1", "--out", out)
    open(out + "/.fcb-crawl.jsonl", "a").write(json.dumps({"k": "file", "url": s.url + "/a", "file": "../../0009-out.md"}) + "\n"); crawl(s, "--no-sitemap", "--out", out, "--resume")
    check("an edited journal cannot write outside --out", sorted(os.listdir(d)) == ["x"] and len([f for f in os.listdir(out) if f.endswith(".md")]) == 2, (os.listdir(d), os.listdir(out)))
def unwritable():
    s = Site({"/": links("/a"), "/a": "<p>a</p>"}); d = scratch(); bad = f"{d}/0001-{s.url[7:].replace(':', '_')}.md"; os.mkdir(bad)
    r = crawl(s, "--no-sitemap", "--out", d); j = open(d + "/.fcb-crawl.jsonl").read()
    check("a page that cannot be written is an error", "1 errors" in r.stderr and '"file":""' not in j, (r.stderr, j))
    os.rmdir(bad); r = crawl(s, "--no-sitemap", "--out", d, "--resume"); check("and --resume tries it again", s.log.count("/") == 2 and "2 pages" in r.stderr, (s.log, r.stderr))
def crash():
    # What a crash between writing a page and noting it leaves: a file whose "page" line is missing.
    s = Site({"/": links("/a", "/b"), "/a": "<p>a</p>", "/b": "<p>b</p>"}); d = scratch(); J = d + "/.fcb-crawl.jsonl"; crawl(s, "--no-sitemap", "--out", d); before = sorted(os.listdir(d))
    rows = open(J).read().splitlines(True); last = [i for i, x in enumerate(rows) if '"k":"page"' in x][-1]; del rows[last]; open(J, "w").writelines(rows)
    r = crawl(s, "--no-sitemap", "--out", d, "--resume"); check("a page written but not noted keeps its file name", r.returncode == 0 and sorted(os.listdir(d)) == before and "3 pages" in r.stderr, (before, os.listdir(d), r.stderr))
def grows():
    pages = {f"/m{i}": "<p>x</p>" for i in range(30)}
    s = Site(lambda p: {**pages, "/": links("/deep"), "/deep": links("/deeper"), "/deeper": "<p>x</p>", "/sitemap.xml": "<urlset>" + "".join(f"<url><loc>{s.url}{q}</loc></url>" for q in pages) + "</urlset>"}.get(p))
    d = scratch(); crawl(s, "--limit", "1", "--out", d); r = crawl(s, "--limit", "100", "--out", d, "--resume"); check("--resume with a higher limit still has the whole sitemap", "33 pages" in r.stderr, r.stderr)
    r = crawl(s, "--max-depth", "0", "--out", d, "--resume"); check("--resume with another depth is another crawl", r.returncode == 2 and "different crawl" in r.stderr, r.stderr)
    d = scratch(); crawl(s, "--limit", "1", "--out", d); J = d + "/.fcb-crawl.jsonl"; head = open(J).read().split("\n")[0]; open(J, "w").write(head + '\n{"k":"seed","ke'); r = crawl(s, "--limit", "100", "--out", d, "--resume"); check("a crash before the sitemap was noted starts again", "33 pages" in r.stderr, r.stderr)
def noroom():
    import resource
    s = Site({"/": links(*[f"/p{i}" for i in range(60)]), **{f"/p{i}": "<p>x</p>" for i in range(60)}}); d = scratch()
    r = subprocess.run([FCB, "crawl", s.url + "/", "--delay", "0", "--no-sitemap", "--out", d], capture_output=True, text=True, env=ENV, timeout=25, preexec_fn=lambda: (resource.setrlimit(resource.RLIMIT_FSIZE, (6000, 6000)), __import__("signal").signal(__import__("signal").SIGXFSZ, __import__("signal").SIG_IGN)))
    check("a journal that cannot grow stops the crawl", r.returncode == 1 and "cannot write" in r.stderr and len(s.log) < 60, (r.returncode, len(s.log), r.stderr[-200:]))
def full():
    s = Site({"/": links(*[f"/p{i}" for i in range(60)]), **{f"/p{i}": "<p>x</p>" for i in range(60)}}); d = scratch(); crawl(s, "--no-sitemap", "--limit", "1", "--out", d); s.log.clear(); os.chmod(d, 0o555)
    r = crawl(s, "--no-sitemap", "--out", d, "--resume"); os.chmod(d, 0o755); check("a crawl that cannot write stops", os.geteuid() == 0 or (r.returncode == 1 and len(s.log) < 12 and "cannot write" in r.stderr), (r.returncode, len(s.log), r.stderr[-200:]))
def two():
    s = Site({"/": links(*[f"/p{i}" for i in range(5)]), **{f"/p{i}": "<p>x</p>" for i in range(5)}}, delay=0.3); d = scratch()
    with concurrent.futures.ThreadPoolExecutor(2) as ex: rs = list(ex.map(lambda _: crawl(s, "--out", d), range(2)))
    check("two crawls cannot share a directory", sorted(r.returncode for r in rs) == [0, 2] and len([f for f in os.listdir(d) if f.endswith(".md")]) == 6, ([r.returncode for r in rs], os.listdir(d)))
def journal():
    s = Site({"/": links("/a", "/off"), "/a": links("/b"), "/b": "<p>\u00f1</p>", "/off": (302, {"Location": "http://localhost:1/x"}, "")}); d = scratch(); J = d + "/.fcb-crawl.jsonl"
    crawl(s, "--no-sitemap", "--out", d); whole = open(J, "rb").read(); rows = whole.split(b"\n")
    r = crawl(s, "--no-sitemap", "--out", d, "--resume"); check("resume after an off-site redirect asks for nothing", "0 errors" in r.stderr and b'"url":""' not in open(J, "rb").read(), r.stderr)
    def with_journal(b): open(J, "wb").write(b); return crawl(s, "--no-sitemap", "--out", d, "--resume")
    r1 = with_journal(rows[0][:25]); r2 = crawl(s, "--no-sitemap", "--out", d, "--resume"); check("a torn header does not spoil later runs", r1.returncode == 0 and r2.returncode == 0, (r1.stderr, r2.stderr))
    with_journal(b"\n".join(rows[:3]) + b'\n{"k":"page","url":"' + s.url.encode() + b"/a"); s.log.clear(); r = crawl(s, "--no-sitemap", "--out", d, "--resume"); check("a torn last line loses only itself", r.returncode == 0 and "/a" not in s.log, (s.log, r.stderr))
    r = with_journal(b"\n".join(rows[:3]) + b'\n{"k":"page","title":"\xc3'); check("a journal cut inside a character resumes", r.returncode == 0, r.stderr)
    other = Site({"/evil": "<p>no</p>"}); with_journal(b"\n".join(rows[:2]) + b'\n{"k":"seed","keep":["' + other.url.replace('127.0.0.1', 'localhost').encode() + b'/evil"],"blk":[]}\n'); check("a journal cannot send the crawl elsewhere", other.log == [], other.log)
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
    r = [crawl(s, "--limit", big), run("map", s.url + "/", "--limit", big), run("scrape", s.url + "/", s.url + "/nothing", "--timeout", big), run("scrape", s.url + "/", "--delay", "9" * 30)]
    check("huge numbers do not trap", all(x.returncode in (0, 1) for x in r), [(x.returncode, x.stderr[:80]) for x in r])
    r = [run("scrape", s.url + "/", "--timeout", "soon"), run("serve", "--port", "99127", timeout=3)]; check("numbers that make no sense are refused", all(x.returncode == 2 for x in r), [(x.returncode, x.stderr[:80]) for x in r])
def gz():
    page = gzip.compress(b"<main><p>hello</p></main>" * 50); H = {"Content-Encoding": "gzip"}
    s = Site({"/cut": (200, H, page[:-20]), "/bomb": (200, H, gzip.compress(b"a" * 100_000_000)), "/ok": (200, H, page), "/": links("/cut")})
    r = {p: run("scrape", s.url + p, "--markdown") for p in ("/cut", "/bomb", "/ok")}
    s2 = Site({"/": (200, {"Content-Encoding": "UTF-8"}, "<main><p>hello</p></main>"), "/plain": (200, {"Content-Encoding": "gzip"}, "<main><p>hello</p></main>"), "/br": (200, {"Content-Encoding": "br"}, b"\x0b\x02\x80hello\x03")}); a, b = run("scrape", s2.url + "/", "--markdown"), run("scrape", s2.url + "/br", "--markdown")
    c = run("scrape", s2.url + "/plain", "--markdown"); check("a plain body that claims to be gzip is read", "hello" in c.stdout, c.stderr)
    check("a coding that is no coding is ignored, a real one that was not asked for is an error", "hello" in a.stdout and b.returncode == 1, (a.stderr, b.stdout))
    check("a damaged or enormous gzip body is an error, not text", r["/cut"].returncode == 1 and r["/bomb"].returncode == 1 and "hello" in r["/ok"].stdout, {k: (v.returncode, v.stdout[:60]) for k, v in r.items()})
def fuzz():
    r = random.Random(7); bad = []
    base = [b"User-agent: *\nDisallow: /a*b$\nCrawl-delay: 0\nSitemap: /s.xml\n", b"<urlset><url><loc>/x</loc></url><url><loc><![CDATA[/y?a=%zz]]></loc></url></urlset>", '<main><a href="/ñ?q=%C3">x</a><a href="//">y</a></main><title>é</title>'.encode()]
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
    jobs = [lambda a=a: robots(*a) for a in ROBOTS] + [start_page, huge_delay, big_robots, chain, bare, flags, wanted, slashes, stale, mapped, edited, unwritable, crash, grows, noroom, full, two, journal, sitemap, neighbours, numbers, gz, fuzz]
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        for f in [ex.submit(j) for j in jobs]:
            try: f.result()
            except Exception as e: check("case finished", False, repr(e))
    print(f"{sum(results)}/{len(results)} passed"); sys.exit(0 if all(results) else 1)
