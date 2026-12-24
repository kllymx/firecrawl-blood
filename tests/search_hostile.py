#!/usr/bin/env python3
"""search and serve against a misbehaving SearXNG, sites and callers: python3 tests/search_hostile.py ./fcb

Loopback only.
"""
import http.client, http.server, json, os, random, socket, subprocess, sys, threading, time
FCB = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./fcb")
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("FCB_", "FIRECRAWL"))} | {"FIRECRAWL_CLOUD": "off", "FCB_SEARCH_DELAY_MS": "0"}
results = []
def check(name, ok, got=""): results.append(bool(ok)); print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     got: {str(got)[:400]}"), flush=True)
class Raw:
    """Answers every connection with whatever `reply(path)` returns, byte for byte."""
    def __init__(self, reply):
        self.log = []; self.s = socket.create_server(("127.0.0.1", 0), backlog=64); self.port = self.s.getsockname()[1]
        def one(c):
            try:
                q = c.recv(65536).decode("latin-1"); p = q.split(" ")[1]; self.log.append((time.time(), p)); c.sendall(reply(p))
            except (OSError, IndexError): pass
            finally: c.close()
        def loop():
            while True: threading.Thread(target=one, args=(self.s.accept()[0],), daemon=True).start()
        threading.Thread(target=loop, daemon=True).start()
def ok(b, t="text/html", st="200 OK", more=""): b = b if isinstance(b, bytes) else b.encode(); return f"HTTP/1.1 {st}\r\nContent-Type: {t}\r\nContent-Length: {len(b)}\r\n{more}Connection: close\r\n\r\n".encode() + b
def answer(*urls, title="t", engines=()): return ok(json.dumps({"results": [{"url": u, "title": title, "content": "c"} for u in urls], "unresponsive_engines": list(engines)}), "application/json")
def run(sx, *a, base=""): return subprocess.run([FCB, "search", "q", "--searxng", f"http://127.0.0.1:{sx.port}{base}", *a], capture_output=True, text=True, errors="replace", env=ENV, timeout=60)

site = Raw(lambda p: ok("User-agent: *\nDisallow: /private\nCrawl-delay: 1\n", "text/plain") if p == "/robots.txt" else ok("", st="302 F", more="Location: /private/x\r\n") if p == "/ok" else ok("<main><p>secret</p></main>") if p.startswith("/private") else ok("<main><p>open page</p></main>"))
S = f"http://127.0.0.1:{site.port}"
r = run(Raw(lambda p: answer(S + "/ok", S + "/a", S + "/b")), "--scrape", "--json", "--delay", "0"); web = json.loads(r.stdout)["data"]["web"]
check("a redirect into a disallowed path is not followed", not any(p.startswith("/private") for _, p in site.log) and web[0]["scrape"].get("skipped") == "robots.txt", (site.log, r.stdout))
times = [t for t, p in site.log if p != "/robots.txt"]; check("Crawl-delay holds for scraped results", len(times) == 3 and times[-1] - times[0] > 1.9 and all(b - a > 0.8 for a, b in zip(times, times[1:])), times)
r = run(Raw(lambda p: answer("https://e.com/\x1b]0;P\x07x", "https://e.com/ok", title="a\x1b[2J\u009b31mb", engines=[["e\x1b[31m", "w\r\nx"]])))
check("nothing printed can drive the terminal", "e.com/ok" in r.stdout and not any(c in r.stdout + r.stderr for c in "\x1b\x07\x9b\r"), (r.stdout, r.stderr))
sx = Raw(lambda p: answer("https://e.com/")); run(sx, base="/searxng/"); check("a SearXNG below a path is asked there", sx.log and sx.log[0][1].startswith("/searxng/search?q="), sx.log)
r = run(Raw(lambda p: b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nffffffffffffffff\r\n{}")); check("a chunk size of 2^64-1 is an error", r.returncode == 1 and "trap" not in r.stderr, (r.returncode, r.stderr))
r = run(Raw(lambda p: b"HTTP/1.1 65736 OK\r\n\r\n" + b"{\"results\":[]}")); check("a status of 65736 is an error", r.returncode == 1, (r.returncode, r.stdout))
r = run(Raw(lambda p: ok("[" * 200000, "application/json"))); check("deeply nested JSON is an error", r.returncode == 1 and "trap" not in r.stderr, (r.returncode, r.stderr[:200]))

sx = Raw(lambda p: answer(S + "/ok")); r = run(sx, "--scrape", "--json", "--ignore-robots", "--delay", "0"); w = json.loads(r.stdout)["data"]["web"][0]
check("a scraped result says where it was found and where it ended", w["metadata"]["sourceURL"] == S + "/ok" and w["metadata"]["url"] == S + "/private/x" and w["metadata"]["statusCode"] == 200, w)
check_page = Raw(lambda p: ok("<p>Verify you are human</p>"))
r = run(Raw(lambda p: answer(f"http://127.0.0.1:{check_page.port}/")), "--scrape", "--json", "--ignore-robots"); w = json.loads(r.stdout)["data"]["web"][0]
check("a bot check among the results says so", "did not serve" in w.get("scrape", {}).get("warning", ""), w)
refused = Raw(lambda p: ok("<p>no</p>", st="403 Forbidden"))
fake = Raw(lambda p: ok(json.dumps({"success": True, "data": {"markdown": "FROM CLOUD", "metadata": {"title": "t"}}}), "application/json")); sx = Raw(lambda p: answer(f"http://127.0.0.1:{refused.port}/"))
r = subprocess.run([FCB, "search", "q", "--searxng", f"http://127.0.0.1:{sx.port}", "--scrape", "--json", "--ignore-robots"], capture_output=True, text=True, timeout=30, env=ENV | {"FIRECRAWL_CLOUD": "on", "FIRECRAWL_API_URL": f"http://127.0.0.1:{fake.port}"}); w = json.loads(r.stdout)["data"]["web"][0]
check("a result that came from the cloud says so", w.get("source") == "firecrawl-cloud" and w["markdown"] == "FROM CLOUD", (w, r.stderr))
r = run(refused); check("a SearXNG without JSON is explained", "search.formats" in r.stderr, r.stderr)
r = run(Raw(lambda p: answer("https://www.k\u00f6ln.de/x")), "--site", "k\u00f6ln.de"); check("--site takes a name with accents", "1. " in r.stdout, r.stdout + r.stderr)
r = run(Raw(lambda p: answer("https://e.com/x", engines=[["down", "timeout"]])), "--site", "other.net"); check("results that the filter leaves out are not an engine failure", r.returncode == 0 and "down did not answer" in r.stderr, (r.returncode, r.stderr))
slow = Raw(lambda p: time.sleep(4) or ok("<p>late</p>")); t0 = time.time(); r = run(Raw(lambda p: answer(f"http://127.0.0.1:{slow.port}/")), "--scrape", "--ignore-robots", "--timeout", "500"); check("--timeout is for the scraped results too", "scrape failed" in r.stdout and time.time() - t0 < 3, (time.time() - t0, r.stdout))
for bad in ("localhost:8080", "127.0.0.1:8080", "http://user:hunter2@127.0.0.1:1", "ftp://127.0.0.1/"):
    r = subprocess.run([FCB, "search", "q", "--searxng", bad], capture_output=True, text=True, env=ENV, timeout=20); check(f"a SearXNG address like {bad.split('@')[-1]} is explained", r.returncode == 1 and "must look like" in r.stderr and "hunter2" not in r.stderr, r.stderr)
sx = Raw(lambda p: answer("https://e.com/")); subprocess.run([FCB, "search", "--searxng", f"http://127.0.0.1:{sx.port}", "--", "-snake"], env=ENV, capture_output=True, timeout=20); check("-- ends the flags", sx.log and "q=-snake" in sx.log[0][1], sx.log)
canary = Raw(lambda p: ok("<p>inside</p>")); n = socket.create_server(("127.0.0.1", 0)); port = n.getsockname()[1]; n.close()
sx = Raw(lambda p: answer(f"http://127.0.0.1:{canary.port}/x", f"http://localhost:{canary.port}/y"))
srv = subprocess.Popen([FCB, "serve", "--port", str(port)], env=ENV | {"FCB_SEARXNG_URL": f"http://127.0.0.1:{sx.port}"}, stderr=subprocess.DEVNULL)
def ask(path, body, **h):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=40)
    try: c.request("POST", path, body if isinstance(body, (bytes, str)) else json.dumps(body), {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in h.items()}}); a = c.getresponse(); return a.status, a.read()
    except (OSError, http.client.HTTPException) as e: return 0, repr(e)
    finally: c.close()
try:
    for _ in range(50):
        try: socket.create_connection(("127.0.0.1", port), 1).close(); break
        except OSError: time.sleep(0.1)
    q = {"query": "q"}
    st, b = ask("/v2/search", {**q, "scrapeOptions": {}}); check("serve: results on private addresses are not fetched", st == 200 and b"not allowed" in b and canary.log == [], (st, b, canary.log))
    check("serve: a web page may not search", ask("/v2/search", q, Origin="https://evil.example")[0] == 403)
    check("serve: there is no /v1/search", ask("/v1/search", q)[0] == 404)
    check("serve: scrapeOptions false scrapes nothing", b"scrape" not in ask("/v2/search", {**q, "scrapeOptions": False})[1])
    r = random.Random(3); base = [b'{"query":"q","limit":3,"scrapeOptions":{"onlyMainContent":true}}', b'{"url":"about:blank","waitFor":10,"js":false}']; codes = set()
    for i in range(400):
        b = bytearray(base[i % 2])
        for _ in range(r.randint(1, 5)):
            k = r.randrange(len(b)); b[k:k + r.randint(0, 6)] = r.choice([b"", b"\xff", b"\"", b"{", b"}", b"[", b"9" * 30, b"-1", b"null", b"\\u0000", b"\\ud800"])
            if not b: b = bytearray(b"x")
        codes.add(ask("/v2/search" if i % 2 == 0 else "/v2/scrape", bytes(b))[0])
    check("serve: 400 damaged requests are answered", srv.poll() is None and codes <= {200, 400, 502}, (srv.poll(), codes))
finally: srv.kill(); srv.wait()
print(f"{sum(results)}/{len(results)} passed"); sys.exit(0 if all(results) else 1)
