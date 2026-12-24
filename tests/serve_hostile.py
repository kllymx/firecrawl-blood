#!/usr/bin/env python3
"""serve against callers and addresses it must refuse: python3 tests/serve_hostile.py ./fcb

Loopback only.
"""
import http.client, http.server, json, os, random, socket, subprocess, sys, threading, time
FCB = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./fcb")
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("FCB_", "FIRECRAWL"))} | {"FIRECRAWL_CLOUD": "off"}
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

canary = Raw(lambda p: ok("<p>inside</p>")); n = socket.create_server(("127.0.0.1", 0)); port = n.getsockname()[1]; n.close()
srv = subprocess.Popen([FCB, "serve", "--port", str(port)], env=ENV, stderr=subprocess.DEVNULL)
def ask(path, body, **h):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=40)
    try: c.request("POST", path, body if isinstance(body, (bytes, str)) else json.dumps(body), {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in h.items()}}); a = c.getresponse(); return a.status, a.read()
    except (OSError, http.client.HTTPException) as e: return 0, repr(e)
    finally: c.close()
try:
    for _ in range(50):
        try: socket.create_connection(("127.0.0.1", port), 1).close(); break
        except OSError: time.sleep(0.1)
    q = {"url": "about:blank"}
    check("serve: a program on this machine is served", ask("/v2/scrape", q)[0] == 502 and ask("/v2/scrape", q, Host=f"localhost:{port}")[0] == 502)
    check("serve: a web page's request is refused", ask("/v2/scrape", q, Origin="https://evil.example")[0] == 403 and ask("/v2/scrape", {"url": "x"}, Origin="null")[0] == 403)
    check("serve: a rebound name is refused", ask("/v2/scrape", q, Host="evil.example")[0] == 403 and ask("/v2/scrape", q, Host="127.0.0.1.evil.example")[0] == 403)
    C = canary.port; tried = ["127.0.0.1", "localhost", "2130706433", "0177.0.0.1", "0x7f.1", "127.1", "127.0.0.1.", "0.0.0.0", "[::1]", "[::ffff:127.0.0.1]", "[::ffff:7f00:1]", "u:p@127.0.0.1", "%31%32%37.0.0.1", "\uff11\uff12\uff17.0.0.1", "127\u30020.0.1", "LOCALHOST"]
    got = {h: ask("/v2/scrape", {"url": f"http://{h}:{C}/"})[0] for h in tried}; check(f"serve: {len(tried)} spellings of this machine are refused", canary.log == [] and set(got.values()) == {502}, (got, canary.log))
    r = random.Random(3); base = [b'{"url":"about:blank","onlyMainContent":true}', b'{"url":"about:blank","waitFor":10}']; codes = set()
    for i in range(400):
        b = bytearray(base[i % 2])
        for _ in range(r.randint(1, 5)):
            k = r.randrange(len(b)); b[k:k + r.randint(0, 6)] = r.choice([b"", b"\xff", b"\"", b"{", b"}", b"[", b"9" * 30, b"-1", b"null", b"\\u0000", b"\\ud800"])
            if not b: b = bytearray(b"x")
        codes.add(ask("/v1/scrape" if i % 2 == 0 else "/v2/scrape", bytes(b))[0])
    check("serve: 400 damaged requests are answered", srv.poll() is None and codes <= {200, 400, 502}, (srv.poll(), codes))
finally: srv.kill(); srv.wait()
print(f"{sum(results)}/{len(results)} passed"); sys.exit(0 if all(results) else 1)
