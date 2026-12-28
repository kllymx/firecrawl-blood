#!/usr/bin/env python3
"""TLS 1.2 against a server written to misbehave: python3 tests/tls12_hostile.py ./fcb

Loopback only. Needs the Python `cryptography` package. The server refuses TLS 1.3 and then speaks
TLS 1.2 (ECDHE-RSA-AES128-GCM, X25519) with one deviation per case. Cases run in parallel.
"""
import atexit, collections, concurrent.futures, datetime, hashlib, hmac, http.server, ipaddress, json, os, random, shutil, socket, struct, subprocess, sys, tempfile, threading, time, urllib.request
from cryptography import x509
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

D = tempfile.mkdtemp(prefix="fcb-tls12-"); atexit.register(shutil.rmtree, D, True)
def _mk(cn, iss=None, ikey=None, ca=False, san=None, key=None, ip=None):
    k = key or rsa.generate_private_key(65537, 2048)
    s = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(s).issuer_name(iss or s).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=30))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if not ca:
        b = b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        names = [x509.DNSName(x) for x in san]
        if ip is not None: names.append(x509.IPAddress(ipaddress.ip_address(ip)))
        b = b.add_extension(x509.SubjectAlternativeName(names), False)
    return k, b.sign(ikey or k, hashes.SHA256())
cak, cac = _mk("Test CA", ca=True)
lk, lc = _mk("localhost", cac.subject, cak, san=["localhost"])
_, lc6 = _mk("localhost", cac.subject, cak, san=["localhost"], key=lk, ip="::1")
CA = os.path.join(D, "ca.pem")
open(CA, "wb").write(cac.public_bytes(serialization.Encoding.PEM))
LEAF = lc.public_bytes(serialization.Encoding.DER)
LEAF6 = lc6.public_bytes(serialization.Encoding.DER)

def prf(secret, label, seed, n):
    s = label + seed; a = s; out = b""
    while len(out) < n:
        a = hmac.new(secret, a, hashlib.sha256).digest()
        out += hmac.new(secret, a + s, hashlib.sha256).digest()
    return out[:n]
def rec(t, body): return bytes([t, 3, 3]) + struct.pack(">H", len(body)) + body
def hs(t, body): return bytes([t]) + len(body).to_bytes(3, "big") + body

class Conn:
    def __init__(s, c): s.c = c; s.buf = b""; s.rs = s.ws = 0; s.wk = s.rk = None
    def recvn(s, n):
        while len(s.buf) < n:
            d = s.c.recv(65536)
            if not d: raise EOFError
            s.buf += d
        r, s.buf = s.buf[:n], s.buf[n:]; return r
    def read(s):
        h = s.recvn(5); body = s.recvn(struct.unpack(">H", h[3:])[0]); t = h[0]
        if s.rk and t != 20:
            ex, ct = body[:8], body[8:]
            aad = struct.pack(">QBHH", s.rs, t, 0x0303, len(ct) - 16)
            body = AESGCM(s.rk).decrypt(s.riv + ex, ct, aad); s.rs += 1
        return t, body
    def seal(s, t, body):
        if not s.wk: return rec(t, body)
        ex = struct.pack(">Q", s.ws); aad = struct.pack(">QBHH", s.ws, t, 0x0303, len(body)); s.ws += 1
        return rec(t, ex + AESGCM(s.wk).encrypt(s.wiv + ex, body, aad))
    def send(s, t, body): s.c.sendall(s.seal(t, body))

def handshake(k, m):
    """m: dict of deviations. Returns False if the script ended the connection."""
    t, ch = k.read(); m.setdefault("hellos", []).append(ch)
    body = ch[4:]; cr = body[2:34]; p = 34 + 1 + body[34]
    p += 2 + struct.unpack(">H", body[p:p+2])[0]; p += 1 + body[p]; exts = body[p+2:]
    j = 0; codes = []
    while j < len(exts):
        codes.append(struct.unpack(">H", exts[j:j+2])[0]); j += 4 + struct.unpack(">H", exts[j+2:j+4])[0]
    if 0x002b in codes:                                  # TLS 1.3 ahoy: refuse it, forcing the fallback
        k.c.sendall(rec(21, bytes([2, m.get("alert13", 70)]))); return False
    sr = os.urandom(32)
    if "sr_tail" in m: sr = sr[:32-len(m["sr_tail"])] + m["sr_tail"]
    ext = b"\xff\x01\x00\x01\x00" + (b"" if m.get("no_ems") else b"\x00\x17\x00\x00")
    sh = hs(2, b"\x03\x03" + sr + b"\x00" + b"\xc0\x2f\x00" + struct.pack(">H", len(ext)) + ext)
    certs = m.get("certs", [LEAF])
    cl = b"".join(len(c).to_bytes(3, "big") + c for c in certs)
    cert = hs(11, m.get("cert_body", len(cl).to_bytes(3, "big") + cl))
    eph = x25519.X25519PrivateKey.generate()
    pub = eph.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    pub = m.get("point", pub)
    params = b"\x03" + struct.pack(">H", m.get("group", 0x001d)) + bytes([len(pub)]) + pub
    sig = lk.sign(cr + sr + params, padding.PKCS1v15(), hashes.SHA256())
    ske = hs(12, m.get("ske_body", params + b"\x04\x01" + struct.pack(">H", len(sig)) + sig))
    shd = hs(14, b"")
    msgs = [sh, cert, ske, shd]
    if "msgs" in m: msgs = m["msgs"](msgs)
    if "wrap" in m: k.c = m["wrap"](k.c)
    if "pre" in m: k.c.sendall(m["pre"])
    frag = m.get("frag")
    if frag:
        blob = b"".join(msgs)
        for i in range(0, len(blob), frag): k.c.sendall(rec(22, blob[i:i+frag]))
    elif m.get("coalesce"): k.c.sendall(rec(22, b"".join(msgs)))
    else:
        for x in msgs:
            if m.get("empties"): k.c.sendall(rec(22, b"") * m["empties"])
            k.c.sendall(rec(22, x))
    if m.get("stop_after_flight"): return False
    t, cke = k.read()
    if t != 22: k.reply = (t, cke); return False
    cpub = cke[5:]
    pms = eph.exchange(x25519.X25519PublicKey.from_public_bytes(cpub))
    tr = ch + sh + cert + ske + shd + cke
    sess = hashlib.sha256(tr).digest()
    if m.get("no_ems"): master = prf(pms, b"master secret", cr + sr, 48)
    else: master = prf(pms, b"extended master secret", sess, 48)
    kb = prf(master, b"key expansion", sr + cr, 40)
    t, _ = k.read(); assert t == 20
    k.rk, k.riv = kb[0:16], kb[32:36]
    t, fin = k.read(); tr += fin
    sfin = hs(20, prf(master, b"server finished", hashlib.sha256(tr).digest(), 12))
    def keys(): k.wk, k.wiv = kb[16:32], kb[36:40]
    seq = m.get("finseq", "normal")
    ccs = rec(20, b"\x01")
    if seq == "normal":
        k.c.sendall(ccs); keys(); k.send(22, sfin)
    elif seq == "fin_before_ccs":
        k.c.sendall(rec(22, sfin) + ccs)
    elif seq == "no_ccs":
        keys(); k.send(22, sfin)
    elif seq == "double_ccs":
        k.c.sendall(ccs + ccs); keys(); k.send(22, sfin)
    elif seq == "bad_ccs":
        k.c.sendall(rec(20, b"\x02")); keys(); k.send(22, sfin)
    elif seq == "data_before_fin":
        k.c.sendall(ccs); keys(); k.send(23, b"HTTP/1.1 200 OK\r\n\r\ninjected"); k.send(22, sfin)
    elif seq == "bad_fin":
        k.c.sendall(ccs); keys(); k.send(22, sfin[:-1] + bytes([sfin[-1] ^ 1]))
    elif seq == "fin_plus_extra":
        k.c.sendall(ccs); keys(); k.send(22, sfin + hs(0, b""))
    return True

def page(body, extra=""):
    return ("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n%sConnection: close\r\n\r\n%s" % (len(body), extra, body)).encode()
GOOD = page("<h1>ahoy world</h1><p>" + "text for the round trip. " * 20 + "</p>")
KBODY = "<h1>ahoy world</h1><p>" + "text for the round trip. " * 20 + "</p>"
KEEP_GOOD = ("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n%s" % (len(KBODY.encode()), KBODY)).encode()

def serve(m, log=None, conns=None, host="127.0.0.1"):
    """m: deviations; m['app'](conn) sends the response after the handshake. Returns the port."""
    ls = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET); ls.bind((host, 0)); ls.listen(64); port = ls.getsockname()[1]
    def one(c):
        k = Conn(c); c.settimeout(m.get("srv_timeout", 40))
        try:
            if "raw" in m: k.read(); m["raw"](k); return
            if handshake(k, m):
                if m.get("keep"):
                    served = 0
                    while True:
                        try: t, rq = k.read()
                        except EOFError: break
                        if t != 23: break
                        if log is not None: log.append(rq)
                        if "app_keep" in m: m["app_keep"](k, rq)
                        else: k.send(23, KEEP_GOOD)
                        served += 1
                        if m.get("close_after") is not None and served >= m["close_after"]:
                            return
                else:
                    t, rq = k.read()
                    if log is not None: log.append(rq)
                    if "app" in m: m["app"](k)
                    else:
                        k.send(23, GOOD); k.send(21, b"\x01\x00")
            elif m.get("stop_after_flight"): time.sleep(m.get("linger", 3))
        except Exception as e:
            if log is not None: log.append(("srv-exc", repr(e)))
        finally:
            try: c.shutdown(socket.SHUT_WR); time.sleep(0.2); c.close()
            except OSError: pass
    def loop():
        while True:
            c, _ = ls.accept()
            if conns is not None: conns.append(1)
            threading.Thread(target=one, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return port


FCB = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./fcb")
FUZZ = int(sys.argv[2]) if len(sys.argv) > 2 else 600
def env(**extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("FCB_", "FIRECRAWL"))}
    e["FIRECRAWL_CLOUD"] = "off"; e.update(extra); return e
def run(port, path="/", timeout_ms=8000, extra=(), url=None, **ev):
    a = [FCB, "scrape", url or f"https://localhost:{port}{path}", "--markdown", "--timeout", str(timeout_ms), "--tls12", "--ca-file", CA, *extra]
    t0 = time.time()
    try: r = subprocess.run(a, capture_output=True, text=True, errors="replace", env=env(**ev), timeout=25)
    except subprocess.TimeoutExpired: return "HUNG", "", "killed after 25 s", time.time() - t0
    return r.returncode, r.stdout, r.stderr, time.time() - t0

BASE = [b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 4\r\n\r\nahoy",
        b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nTransfer-Encoding: chunked\r\n\r\n4\r\nahoy\r\n3;x=1\r\nabc\r\n0\r\n\r\n",
        b"HTTP/1.1 302 F\r\nLocation: /n\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 12\r\n\r\n\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03ab"]
def mut(r, b):
    b = bytearray(b)
    for _ in range(r.randint(1, 4)):
        if not b: b.append(r.randrange(256)); continue
        i = r.randrange(len(b)); k = r.randrange(7)
        if k == 0: b[i] = r.randrange(256)
        elif k == 1: b[i] = 0xff
        elif k == 2: b[i] ^= 1 << r.randrange(8)
        elif k == 3: del b[i:]
        elif k == 4: b[i:i] = bytes([r.randrange(256)]) * r.randint(1, 20)
        elif k == 5: del b[i:i + r.randint(1, 8)]
        else: b[i:i] = r.choice([b"\r\n", b"ffffffff", b"0", b":", b" ", b"\x00", b"9999999999"])
    return bytes(b)
def one(seed):
    r = random.Random(seed); kind = seed % 3; m = {"srv_timeout": 8}
    if kind == 0:
        idx = r.randrange(4)
        def msgs(ms, idx=idx):
            ms = list(ms); ms[idx] = mut(r, ms[idx]); return ms
        m["msgs"] = msgs
        if r.random() < .3: m["frag"] = r.randint(1, 60)
    elif kind == 1:
        # the server's whole first flight, as records, damaged anywhere: headers, lengths, contents
        class Damaged:
            def __init__(self, c): self.c = c; self.left = 1
            def sendall(self, b):
                if self.left and b[:1] == b"\x16": self.left = 0; b = mut(r, b)
                self.c.sendall(b)
            def __getattr__(self, n): return getattr(self.c, n)
        m["wrap"] = Damaged; m["coalesce"] = True
    else:
        body = mut(r, r.choice(BASE))
        def app(k, body=body):
            n = r.choice([1, 3, 17, 16000])
            for i in range(0, len(body), n): k.send(23, body[i:i+n])
            if r.random() < .7: k.send(21, b"\x01\x00")
        m["app"] = app
    p = serve(m)
    rc, out, err, dt = run(p, timeout_ms=2500)
    return seed, kind, rc, err

results, lock = [], threading.Lock()
def check(name, ok, got=""):
    with lock:
        results.append(bool(ok)); print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     got: {str(got)[:400]}"), flush=True)
def http_raw(*parts, close=True):
    def app(k):
        for p in parts: k.send(23, p)
        if close: k.send(21, b"\x01\x00")
    return {"app": app}
CH = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nTransfer-Encoding: chunked\r\n\r\n"
def swap(i, j):
    def f(ms): ms = list(ms); ms[i], ms[j] = ms[j], ms[i]; return ms
    return f
GOOD_CASES = [("a plain page", {}), ("1-byte handshake fragments", {"frag": 1}), ("the whole flight in one record", {"coalesce": True}), ("empty handshake records", {"empties": 100}),
    ("a warning about the server name is not an error", {"pre": rec(21, b"\x01\x70")}),
    ("103 Early Hints before the answer", http_raw(b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n" + GOOD)),
    ("two HelloRequests are ignored", {"app": lambda k: (k.send(22, bytes(4)), k.send(22, bytes(4)), k.send(23, GOOD), k.send(21, b"\x01\x00"))}),
    ("chunked, a byte per record", http_raw(CH, *[bytes([b]) for b in b"5;x=1\r\nahoy \r\n6\r\nmundo.\r\n0\r\n\r\n"])),
    ("chunked with final trailers", http_raw(CH, b"4\r\nahoy\r\n0\r\nX-Test: 1\r\nX-Other: 2\r\n\r\n"))]
BAD_CASES = [("chunk size 2^64-1", http_raw(CH + b"ffffffffffffffff\r\nahoy")), ("chunk size 2^64-2 after a chunk", http_raw(CH + b"4\r\nahoy\r\nfffffffffffffffe\r\nx")),
    ("chunk size with a sign", http_raw(CH + b"+4\r\nahoy\r\n0\r\n\r\n")), ("chunk without its CRLF", http_raw(CH + b"4\r\nhelloXX0\r\n\r\n")), ("chunked body cut short", http_raw(CH + b"4\r\nahoy\r\n")),
    ("chunked zero chunk without final CRLF", http_raw(CH + b"4\r\nahoy\r\n0\r\n")), ("chunked trailer without final blank line", http_raw(CH + b"4\r\nahoy\r\n0\r\nX-Test: 1\r\n")),
    ("chunked trailer cut before CRLF", http_raw(CH + b"4\r\nahoy\r\n0\r\nX-Test")),
    ("Content-Length 2^64-1", http_raw(b"HTTP/1.1 200 OK\r\nContent-Length: 18446744073709551615\r\n\r\nahoy")), ("Content-Length with a sign", http_raw(b"HTTP/1.1 200 OK\r\nContent-Length: +4\r\n\r\nahoy")),
    ("status 65736", http_raw(b"HTTP/1.1 65736 OK\r\nContent-Length: 4\r\n\r\nahoy")), ("endless interim responses", http_raw(*[b"HTTP/1.1 100 Continue\r\n\r\n"] * 50)),
    ("no close_notify on a body without length", http_raw(b"HTTP/1.1 200 OK\r\n\r\nahoy", close=False)),
    ("Finished before ChangeCipherSpec", {"finseq": "fin_before_ccs"}), ("no ChangeCipherSpec", {"finseq": "no_ccs"}), ("two ChangeCipherSpecs", {"finseq": "double_ccs"}), ("a wrong ChangeCipherSpec", {"finseq": "bad_ccs"}),
    ("data before Finished", {"finseq": "data_before_fin"}), ("a wrong Finished", {"finseq": "bad_fin"}), ("a message glued to Finished", {"finseq": "fin_plus_extra"}),
    ("Certificate before ServerHello", {"msgs": swap(0, 1)}), ("ServerKeyExchange before Certificate", {"msgs": swap(1, 2)}), ("Certificate twice", {"msgs": lambda m: [m[0], m[1], m[1], m[2], m[3]]}),
    ("no ServerKeyExchange", {"msgs": lambda m: [m[0], m[1], m[3]]}), ("data after ServerHelloDone", {"msgs": lambda m: [m[0] + m[1] + m[2] + m[3] + hs(0, b"")]}),
    ("downgrade sentinel 01", {"sr_tail": b"DOWNGRD\x01"}), ("downgrade sentinel 00", {"sr_tail": b"DOWNGRD\x00"}), ("X25519 low-order point", {"point": bytes(32)}), ("short X25519 point", {"point": b"\x09" * 31}),
    ("P-256 point off the curve", {"group": 0x17, "point": b"\x04" + b"\x01" * 64}), ("P-384 point off the curve", {"group": 0x18, "point": b"\x04" + b"\x01" * 96}), ("a curve that was not offered", {"group": 0x19, "point": b"\x04" + b"\x01" * 132}),
    ("no certificate", {"certs": []}), ("eleven certificates", {"certs": [LEAF] * 11}), ("an empty certificate", {"certs": [LEAF, b""]}), ("early ChangeCipherSpec", {"pre": rec(20, b"\x01")}), ("huge message length", {"pre": rec(22, b"\x02\xff\xff\xff")}),
    ("record of 65535 bytes", {"pre": b"\x16\x03\x03\xff\xff"}), ("empty alert", {"pre": rec(21, b"")}), ("two name warnings", {"pre": rec(21, b"\x01\x70") * 2})]

def good(c):
    rc, out, err, dt = run(serve(c[1])); check("works: " + c[0], rc == 0 and "ahoy" in out and "HTTP/" not in out, (rc, out[:80], err))
def bad(c):
    rc, out, err, dt = run(serve(c[1]), timeout_ms=4000); check("refused: " + c[0], rc == 1 and "ahoy" not in out and "trap" not in err and dt < 8, (rc, dt, out[:80], err))

def ems():
    p = serve({"no_ems": True})
    rc, out, err, _ = run(p); check("no extended_master_secret: refused, and the error names the host", rc == 1 and "--tls12-no-ems localhost" in err, (rc, err))
    rc, out, err, _ = run(p, extra=["--tls12-no-ems", "localhost"]); check("no extended_master_secret: accepted from a named host", rc == 0 and "ahoy" in out, (rc, err))
    rc, out, err, _ = run(p, FCB_TLS12_NO_EMS="a.test, localhost"); check("no extended_master_secret: accepted from FCB_TLS12_NO_EMS", rc == 0 and "ahoy" in out, (rc, err))
    rc, out, err, _ = run(p, extra=["--tls12-no-ems", "other.test"], FCB_TLS12_NO_EMS="host.localhost"); check("no extended_master_secret: another host's exception does not count", rc == 1, (rc, out[:80], err))
def names():
    def sni(ch):
        p = 38 + 1 + ch[38]; p += 2 + struct.unpack(">H", ch[p:p+2])[0]; p += 1 + ch[p]; p += 2
        while p < len(ch):
            t, n = struct.unpack(">HH", ch[p:p+4])
            if t == 0: return ch[p+9:p+4+n]
            p += 4 + n
    a, b = {}, {}; run(serve(a)); p = serve(b); run(p, url=f"https://127.0.0.1:{p}/")
    check("a name is sent as server_name, an address is not", sni(a["hellos"][-1]) == b"localhost" and sni(b["hellos"][-1]) is None, (sni(a["hellos"][-1]), sni(b["hellos"][-1])))
    c = {"certs": [LEAF6]}; q = serve(c, host="::1")
    rc, out, err, _ = run(q, url=f"https://[::1]:{q}/")
    got_sni = sni(c["hellos"][-1]) if c.get("hellos") else "no hello"
    check("an IPv6 address in brackets gets no server_name", rc == 0 and "ahoy" in out and got_sni is None, (rc, out[:80], err, got_sni))
def once():
    import ssl
    # A redirects once, over TLS 1.3, to a server that only has 1.2.
    seen = []; b = {}; p = serve(b)
    class A(http.server.BaseHTTPRequestHandler):
        def do_GET(s): seen.append(s.path); s.send_response(302); s.send_header("Location", f"https://localhost:{p}/x"); s.send_header("Content-Length", "0"); s.end_headers()
        def log_message(*a): pass
    w = http.server.ThreadingHTTPServer(("127.0.0.1", 0), A); cx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); cx.minimum_version = ssl.TLSVersion.TLSv1_3
    key = os.path.join(D, "leaf.key"); open(key, "wb").write(lk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())); pem = os.path.join(D, "leaf.pem"); open(pem, "wb").write(lc.public_bytes(serialization.Encoding.PEM))
    cx.load_cert_chain(pem, key); w.socket = cx.wrap_socket(w.socket, server_side=True); threading.Thread(target=w.serve_forever, daemon=True).start()
    rc, out, err, _ = run(w.server_address[1]); check("a redirect on the way to a TLS 1.2 server is asked for once", rc == 0 and "ahoy" in out and seen == ["/"] and len(b["hellos"]) == 2, (rc, seen, len(b.get("hellos", [])), err))
def hops():
    for loc, name in (("", "an empty Location ends the redirects"), ("https://u:pw@localhost:%d/x", "a redirect with a password is refused")):
        log = []; m = {}; port = serve(m, log); m["app"] = lambda k: (k.send(23, b"HTTP/1.1 302 F\r\nContent-Type: text/html\r\nContent-Length: 2\r\nLocation: " + loc.replace("%d", str(port)).encode() + b"\r\n\r\nhi"), k.send(21, b"\x01\x00"))
        rc, out, err, _ = run(port); check(name, len(log) == 1 and "ahoy" not in out, (log, rc, out, err))
    rc, out, err, _ = run(serve({}), extra=["--tls12-no-ems", "intranet"]); check("--tls12-no-ems takes a name without dots", rc == 0, err)
def scsv():
    m = {}; run(serve(m)); check("the second hello says it is a fallback", b"\x56\x00" in m["hellos"][-1][39:60], m["hellos"][-1][:60])
def flood():
    def app(k):
        k.c.settimeout(None)
        while True: k.c.sendall(b"".join(k.seal(22, bytes(4)) for _ in range(500)))
    rc, out, err, dt = run(serve({"app": app, "srv_timeout": None}), timeout_ms=4000); check("a flood of HelloRequests ends", rc == 1 and dt < 8, (rc, dt, err))
def deaf():
    def app(k): time.sleep(20)
    rc, out, err, dt = run(serve({"app": app}), timeout_ms=3000); check("a server that never answers times out", rc == 1 and dt < 6, (rc, dt, err))
def slow_hops():
    def app(k): time.sleep(1.2); k.send(23, b"HTTP/1.1 302 F\r\nLocation: /next\r\nContent-Length: 0\r\n\r\n"); k.send(21, b"\x01\x00")
    rc, out, err, dt = run(serve({"app": app}), timeout_ms=3000); check("--timeout covers every redirect together", rc == 1 and "timed out" in err and dt < 4.5, (rc, dt, err))
def tiny():
    def app(k):
        k.send(23, CH); blob = b"1\r\na\r\n" * 300000
        for i in range(0, len(blob), 16000): k.send(23, blob[i:i + 16000])
        k.c.sendall(b"".join(k.seal(23, b"1\r\na\r\n") for _ in range(3000)) + k.seal(23, b"0\r\n\r\n") + k.seal(21, b"\x01\x00"))
    rc, out, err, dt = run(serve({"app": app}), timeout_ms=9000); check("300,000 one-byte chunks take linear time", rc == 0 and len(out) > 300000 and dt < 4, (rc, dt, len(out), err))
def plain():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(s): s.send_response(200); s.send_header("Content-Length", "4"); s.end_headers(); s.wfile.write(b"ahoy")
        def log_message(*a): pass
    w = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=w.serve_forever, daemon=True).start()
    rc, out, err, _ = run(serve(http_raw(b"HTTP/1.1 302 F\r\nLocation: http://localhost:%d/\r\nContent-Length: 0\r\n\r\n" % w.server_address[1])))
    check("a TLS 1.2 host can redirect to its plain http port", rc == 0 and "ahoy" in out, (rc, err))
def served():
    s = socket.create_server(("127.0.0.1", 0)); n = s.getsockname()[1]; s.close()
    p = subprocess.Popen([FCB, "serve", "--port", str(n), "--allow-private", "--tls12", "--ca-file", CA], env=env(), stderr=subprocess.DEVNULL)
    def ask(port):
        q = urllib.request.Request(f"http://127.0.0.1:{n}/v2/scrape", json.dumps({"url": f"https://localhost:{port}/"}).encode(), {"Content-Type": "application/json"})
        try: return json.load(urllib.request.urlopen(q, timeout=40))
        except urllib.error.HTTPError as e: return json.load(e)
        except OSError as e: return repr(e)
    try:
        for _ in range(50):
            try: urllib.request.urlopen(f"http://127.0.0.1:{n}/", timeout=1); break
            except OSError: time.sleep(0.1)
        a, b = ask(serve(BAD_CASES[0][1])), ask(serve({}))
        check("serve outlives a hostile chunk size", p.poll() is None and isinstance(a, dict) and not a["success"] and isinstance(b, dict) and b["success"], (p.poll(), a, b))
    finally: p.kill(); p.wait()
def pool_reuse():
    log = []; conns = []; port = serve({"keep": True}, log, conns)
    n = 20
    urls = [f"https://localhost:{port}/p{i}" for i in range(n)]
    r = subprocess.run([FCB, "scrape", *urls, "--markdown", "--timeout", "15000", "--tls12", "--ca-file", CA], capture_output=True, text=True, errors="replace", env=env(), timeout=60)
    check(f"{n} pages to one TLS 1.2 origin reuse connections (not one per page)", r.returncode == 0 and r.stdout.count("ahoy") >= n and len(conns) <= 3, (r.returncode, len(conns), len(log), r.stderr[:200]))

def stale_close():
    log = []; conns = []; port = serve({"keep": True, "close_after": 1}, log, conns)
    n = 3
    urls = [f"https://localhost:{port}/p{i}" for i in range(n)]
    r = subprocess.run([FCB, "scrape", *urls, "--markdown", "--timeout", "15000", "--tls12", "--ca-file", CA], capture_output=True, text=True, errors="replace", env=env(), timeout=60)
    check("a pooled connection the server closed is retried fresh", r.returncode == 0 and r.stdout.count("ahoy") >= n, (r.returncode, len(conns), r.stdout[:120], r.stderr[:200]))

def timeout_pool():
    log = []; conns = []
    def app_keep(k, rq):
        if b"/slow " in rq or b"/slow\r" in rq:
            time.sleep(3)
        else:
            k.send(23, KEEP_GOOD)
    port = serve({"keep": True, "app_keep": app_keep}, log, conns)
    urls = [f"https://localhost:{port}/slow", f"https://localhost:{port}/ok"]
    r = subprocess.run([FCB, "scrape", *urls, "--markdown", "--timeout", "1200", "--tls12", "--ca-file", CA], capture_output=True, text=True, errors="replace", env=env(), timeout=30)
    check("a timed-out TLS 1.2 page does not poison the next page", r.returncode == 1 and "ahoy" in r.stdout, (r.returncode, r.stdout[:80], r.stderr[:160]))

def api_key_never_12():
    log = []; conns = []; port = serve({}, log, conns)
    e = env(FIRECRAWL_CLOUD="on", FIRECRAWL_API_URL=f"https://localhost:{port}", FIRECRAWL_API_KEY="secret-key-123")
    r = subprocess.run([FCB, "scrape", "https://example.invalid/", "--timeout", "4000", "--tls12"], capture_output=True, text=True, errors="replace", env=e, timeout=30)
    got = [x for x in log if isinstance(x, bytes)]
    leaked = any(b"Authorization" in x or b"secret-key-123" in x for x in got)
    check("Firecrawl API key is never sent over TLS 1.2", not leaked and len(conns) >= 1 and r.returncode != 0, (r.returncode, len(conns), len(got), [x[:160] for x in got[:2]], r.stderr[:200]))

def concurrent_serve():
    log = []; conns = []; sport = serve({"keep": True}, log, conns)
    s = socket.create_server(("127.0.0.1", 0)); n = s.getsockname()[1]; s.close()
    p = subprocess.Popen([FCB, "serve", "--port", str(n), "--allow-private", "--tls12", "--ca-file", CA], env=env(), stderr=subprocess.DEVNULL)
    def ask(i):
        q = urllib.request.Request(f"http://127.0.0.1:{n}/v2/scrape", json.dumps({"url": f"https://localhost:{sport}/c{i}"}).encode(), {"Content-Type": "application/json"})
        try: return json.load(urllib.request.urlopen(q, timeout=40)).get("success", False)
        except Exception: return False
    try:
        for _ in range(50):
            try: urllib.request.urlopen(f"http://127.0.0.1:{n}/", timeout=1); break
            except OSError: time.sleep(0.1)
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            oks = list(ex.map(ask, range(12)))
        check("serve reuses TLS 1.2 connections safely under concurrency", all(oks) and p.poll() is None, (oks, p.poll(), len(conns)))
    finally:
        p.kill(); p.wait()

def deadline_reuse():
    events = []; conns = []
    def app_keep(k, rq):
        path = rq.split(b" ")[1]
        events.append(path)
        if path == b"/slow1": time.sleep(0.70)
        elif path == b"/slow2": time.sleep(0.85)
        k.send(23, KEEP_GOOD)
    port = serve({"keep": True, "app_keep": app_keep}, None, conns)
    urls = [f"https://localhost:{port}/slow1", f"https://localhost:{port}/slow2"]
    r = subprocess.run([FCB, "scrape", *urls, "--markdown", "--timeout", "1000", "--tls12", "--ca-file", CA],
                       capture_output=True, text=True, errors="replace", env=env(), timeout=30)
    check("a reused TLS 1.2 connection uses the new request's deadline, without a duplicate request",
          r.returncode == 0 and r.stdout.count("ahoy") >= 2 and events.count(b"/slow1") == 1 and events.count(b"/slow2") == 1,
          (r.returncode, events, r.stdout[:80], r.stderr[:200]))

def multi_origin_concurrent():
    servers = []
    for i in range(3):
        body = f"<h1>MARKER-{i}</h1><p>" + "text for the round trip. " * 20 + "</p>"
        reply = ("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)).encode()
        servers.append(serve({"keep": True, "app_keep": lambda k, rq, reply=reply: k.send(23, reply)}, None, []))
    s = socket.create_server(("127.0.0.1", 0)); n = s.getsockname()[1]; s.close()
    p = subprocess.Popen([FCB, "serve", "--port", str(n), "--allow-private", "--tls12", "--ca-file", CA], env=env(), stderr=subprocess.DEVNULL)
    def ask(i):
        si = i % 3
        q = urllib.request.Request(f"http://127.0.0.1:{n}/v2/scrape",
                                   json.dumps({"url": f"https://localhost:{servers[si]}/origin-{i}"}).encode(),
                                   {"Content-Type": "application/json"})
        try:
            body = json.load(urllib.request.urlopen(q, timeout=40)).get("data", {}).get("markdown", "")
            other = any(f"MARKER-{j}" in body for j in range(3) if j != si)
            return f"MARKER-{si}" in body and not other
        except Exception as e:
            return False
    try:
        for _ in range(50):
            try: urllib.request.urlopen(f"http://127.0.0.1:{n}/", timeout=1); break
            except OSError: time.sleep(0.1)
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            oks = list(ex.map(ask, range(24)))
        check("concurrent TLS 1.2 requests to different origins never cross connections", all(oks) and p.poll() is None, (oks, p.poll()))
    finally:
        p.kill(); p.wait()

def fuzz():
    res = collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(6) as ex:
        for seed, kind, rc, err in ex.map(one, range(FUZZ)): res[rc] += 1
    check(f"{FUZZ} damaged sessions: no crash, no hang", set(res) <= {0, 1}, res)

if __name__ == "__main__":
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        fs = [ex.submit(good, c) for c in GOOD_CASES] + [ex.submit(bad, c) for c in BAD_CASES] + [ex.submit(f) for f in (ems, names, once, hops, scsv, flood, deaf, slow_hops, tiny, plain, served, pool_reuse, stale_close, timeout_pool, api_key_never_12, concurrent_serve, deadline_reuse, multi_origin_concurrent, fuzz)]
        for f in fs:
            try: f.result()
            except Exception as e: check("case finished", False, repr(e))
    print(f"{sum(results)}/{len(results)} passed"); sys.exit(0 if all(results) else 1)
