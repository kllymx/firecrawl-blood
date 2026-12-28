#!/usr/bin/env python3
"""TLS 1.2 integration tests: fcb against a local `openssl s_server` (TLS 1.2 only), directly and
through a small proxy that damages the traffic.

    python3 tests/tls12_integration.py [path/to/fcb]

Needs openssl and the Python `cryptography` package (to make the test certificates).
Every case states what must happen. Cases marked FAIL must not return the page."""
import atexit, datetime, ipaddress, os, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time

FCB = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.abspath("fcb")
from cryptography import x509
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, ec

T = tempfile.mkdtemp(prefix="fcb-tls12-"); atexit.register(shutil.rmtree, T, True)
def mk(name, issuer=None, ikey=None, ca=False, san=None, kind="rsa", nb=-1, na=3650, ip_san=None):
    key = rsa.generate_private_key(65537, 2048) if kind == "rsa" else ec.generate_private_key(ec.SECP256R1())
    subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(subj).issuer_name(issuer or subj).public_key(key.public_key())
         .serial_number(x509.random_serial_number())
         .not_valid_before(now + datetime.timedelta(days=nb)).not_valid_after(now + datetime.timedelta(days=na)))
    b = b.add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    if ca:
        b = b.add_extension(x509.KeyUsage(True, False, False, False, False, True, False, False, False), critical=True)
    else:
        b = b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        names = [x509.DNSName(d) for d in (san or [])] + [x509.IPAddress(ipaddress.ip_address(d)) for d in (ip_san or [])]
        b = b.add_extension(x509.SubjectAlternativeName(names), critical=False)
    return key, b.sign(ikey or key, hashes.SHA256())
def save(n, key, cert):
    open(f"{T}/{n}.key", "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    open(f"{T}/{n}.pem", "wb").write(cert.public_bytes(serialization.Encoding.PEM))
cak, cac = mk("Test CA", ca=True); save("ca", cak, cac)
ok_, oc_ = mk("Other CA", ca=True); save("otherca", ok_, oc_)
for n, kw in {"rsa": dict(san=["localhost"]), "ec": dict(san=["localhost"], kind="ec"),
              "expired": dict(san=["localhost"], nb=-30, na=-10), "notyet": dict(san=["localhost"], nb=10, na=100),
              "wrongname": dict(san=["other.test"])}.items():
    k, c = mk(n, cac.subject, cak, **kw); save(n, k, c)
k, c = mk("unk", oc_.subject, ok_, san=["localhost"]); save("unknownca", k, c)

PAGE = "<h1>hello world</h1><p>" + "text for the round trip. " * 20 + "</p>"
def http(body, extra=""):
    return f"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: {len(body.encode())}\r\n{extra}\r\n{body}"
open(f"{T}/index.html", "w").write(http(PAGE))
big = "<h1>hello big</h1>" + "".join(f"<p>paragraph {i} " + "word " * 30 + "</p>" for i in range(1500))
open(f"{T}/big.html", "w").write(http(big))
chunks = "".join(f"{len(p.encode()):x}\r\n{p}\r\n" for p in ["<h1>hello ", "in chunks</h1><p>", "some long test text " * 12, "</p>"]) + "0\r\n\r\n"
open(f"{T}/chunked.html", "w").write("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nTransfer-Encoding: chunked\r\n\r\n" + chunks)
open(f"{T}/redir.html", "w").write("HTTP/1.1 302 Found\r\nLocation: /index.html\r\nContent-Length: 0\r\n\r\n")

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

def start_server(cert="rsa", args=()):
    port = free_port()
    p = subprocess.Popen(["openssl", "s_server", "-accept", f"127.0.0.1:{port}", "-cert", f"{T}/{cert}.pem", "-key", f"{T}/{cert}.key",
                          "-tls1_2", "-HTTP", "-quiet", *args], cwd=T, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.PIPE)
    for _ in range(50):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); break
        except OSError: time.sleep(0.1)
    return p, port

# ---- damaging proxy: relays client<->server, changes the server's bytes in one chosen way
def records(buf):
    out = []
    while len(buf) >= 5:
        n = struct.unpack(">H", buf[3:5])[0]
        if len(buf) < 5 + n: break
        out.append((buf[0], buf[1:3], bytearray(buf[5:5 + n]))); buf = buf[5 + n:]
    return out, buf

def damage(mode, state, typ, ver, body):
    if typ == 22 and not state["ccs"]:
        i = 0
        while i + 4 <= len(body):
            mt = body[i]; ml = int.from_bytes(body[i + 1:i + 4], "big")
            if mode == "flip_ske" and mt == 12: body[i + 4 + ml - 1] ^= 1
            if mode == "flip_cert" and mt == 11: body[i + 4 + 60] ^= 1
            if mode == "downgrade" and mt == 2: body[i + 4 + 2 + 31] = 1; body[i + 4 + 2 + 24:i + 4 + 2 + 31] = b"DOWNGRD"[:7]; body[i + 4 + 2 + 31] = 1
            if mode == "strip_reneg" and mt == 2:
                hs = bytes(body[i + 4:i + 4 + ml]); sid = hs[34]; p = 35 + sid + 3; el = int.from_bytes(hs[p:p + 2], "big"); exts = hs[p + 2:p + 2 + el]
                keep = b""; j = 0
                while j < len(exts):
                    c = exts[j:j + 2]; l = int.from_bytes(exts[j + 2:j + 4], "big")
                    if c != b"\xff\x01": keep += exts[j:j + 4 + l]
                    j += 4 + l
                nh = hs[:p] + len(keep).to_bytes(2, "big") + keep
                body[i:i + 4 + ml] = bytes([2]) + len(nh).to_bytes(3, "big") + nh
                return body
            i += 4 + ml
    if typ == 20: state["ccs"] = True
    elif typ in (22, 23) and state["ccs"]:
        state["enc"] += 1
        if mode == "flip_finished" and typ == 22 and state["enc"] == 1: body[len(body) // 2] ^= 1
        if mode == "flip_app" and typ == 23 and state["enc"] >= 1: body[len(body) // 2] ^= 1
    return body

def start_proxy(target, mode, count=None):
    ls = socket.socket(); ls.bind(("127.0.0.1", 0)); ls.listen(4); port = ls.getsockname()[1]
    def handle(c):
        try: s = socket.create_connection(("127.0.0.1", target))
        except OSError: c.close(); return
        state = {"ccs": False, "enc": 0}
        def up():
            try:
                while (d := c.recv(65536)): s.sendall(d)
            except OSError: pass
            try: s.shutdown(socket.SHUT_WR)
            except OSError: pass
        threading.Thread(target=up, daemon=True).start()
        buf = b""
        try:
            while (d := s.recv(65536)):
                buf += d; recs, buf = records(buf)
                for typ, ver, body in recs:
                    body = damage(mode, state, typ, ver, body)
                    c.sendall(bytes([typ]) + bytes(ver) + struct.pack(">H", len(body)) + bytes(body))
        except OSError: pass
        c.close(); s.close()
    def serve():
        while True:
            try: c, _ = ls.accept()
            except OSError: return
            if count is not None: count.append(1)
            threading.Thread(target=handle, args=(c,), daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    return port

def run_fcb(port, path="index.html", ca="ca", extra=(), env=None, tls12=True):
    e = dict(os.environ, FIRECRAWL_CLOUD="off"); e.update(env or {})
    args = [FCB, "scrape", f"https://localhost:{port}/{path}", "--markdown", "--timeout", "15000"]
    if tls12: args.append("--tls12")
    args += list(extra)
    if ca: args += ["--ca-file", f"{T}/{ca}.pem"]
    r = subprocess.run(args, capture_output=True, text=True, env=e, timeout=60)
    return r.returncode, r.stdout, r.stderr

passed = failed = 0
def check(name, cond, detail=""):
    global passed, failed
    if cond: passed += 1; print(f"  ok    {name}")
    else: failed += 1; print(f"  FAIL  {name}  {detail}")

def good(name, cert="rsa", args=(), path="index.html", want="hello", **kw):
    p, port = start_server(cert, args)
    try:
        rc, out, err = run_fcb(port, path, **kw)
        check(name, rc == 0 and want in out, f"rc={rc} out={out[:80]!r} err={err[:200]!r}")
    finally: p.kill(); p.wait()

def bad(name, why, cert="rsa", args=(), mode=None, path="index.html", **kw):
    p, port = start_server(cert, args)
    try:
        tp = start_proxy(port, mode) if mode else port
        rc, out, err = run_fcb(tp, path, **kw)
        check(name, rc != 0 and "hello" not in out and why in err, f"rc={rc} out={out[:60]!r} err={err[:240]!r}")
    finally: p.kill(); p.wait()

print("must work")
p, port = start_server("rsa")
rc, out, err = run_fcb(port, tls12=False)
p.kill(); p.wait()
check("TLS 1.2 fallback is off unless --tls12 is given", rc != 0 and "hello" not in out, f"rc={rc} out={out[:80]!r} err={err[:200]!r}")
good("RSA cert, ECDHE-RSA-AES128-GCM, X25519", args=["-cipher", "ECDHE-RSA-AES128-GCM-SHA256", "-groups", "X25519"])
good("RSA cert, ECDHE-RSA-AES256-GCM, P-256", args=["-cipher", "ECDHE-RSA-AES256-GCM-SHA384", "-groups", "P-256"])
good("RSA cert, ECDHE-RSA-CHACHA20, P-384", args=["-cipher", "ECDHE-RSA-CHACHA20-POLY1305", "-groups", "P-384"])
good("ECDSA cert, ECDHE-ECDSA-AES128-GCM", cert="ec", args=["-cipher", "ECDHE-ECDSA-AES128-GCM-SHA256", "-groups", "P-256"])
good("ECDSA cert, ECDHE-ECDSA-AES256-GCM, X25519", cert="ec", args=["-cipher", "ECDHE-ECDSA-AES256-GCM-SHA384", "-groups", "X25519"])
good("ECDSA cert, ECDHE-ECDSA-CHACHA20", cert="ec", args=["-cipher", "ECDHE-ECDSA-CHACHA20-POLY1305"])
good("RSA-PSS signature on ServerKeyExchange", args=["-sigalgs", "RSA-PSS+SHA256"])
good("RSA PKCS#1 SHA-384 signature", args=["-sigalgs", "RSA+SHA384"])
good("RSA PKCS#1 SHA-512 signature", args=["-sigalgs", "RSA+SHA512"])
good("several records (300 KB page)", path="big.html", want="hello big")
good("chunked body", path="chunked.html", want="hello in chunks")
good("redirect followed over TLS 1.2", path="redir.html")
good("CA from FCB_CA_FILE", ca=None, env={"FCB_CA_FILE": f"{T}/ca.pem"})

print("TLS 1.3 servers")
def tls13(cert):
    """A TLS 1.3 server behind a relay that counts connections."""
    port = free_port(); n = []
    p = subprocess.Popen(["openssl", "s_server", "-accept", f"127.0.0.1:{port}", "-cert", f"{T}/{cert}.pem", "-key", f"{T}/{cert}.key", "-min_protocol", "TLSv1.2", "-HTTP", "-quiet"], cwd=T, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.PIPE)
    for _ in range(50):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); break
        except OSError: time.sleep(0.1)
    return p, start_proxy(port, None, n), n
p, port, n = tls13("rsa"); rc, out, err = run_fcb(port); p.kill(); p.wait(); check("a TLS 1.3 server is read as before, in one connection", rc == 0 and "hello" in out and len(n) == 1, (rc, len(n), err))
for cert, why in (("expired", "expired"), ("wrongname", "hostname"), ("unknownca", "unknown")):
    p, port, n = tls13(cert); rc, out, err = run_fcb(port); p.kill(); p.wait(); check(f"a bad certificate ({cert}) over TLS 1.3 is final: no second try over 1.2", rc != 0 and why in err.lower() and len(n) == 1, (rc, len(n), err))

print("TLS 1.2 and TLS 1.3 mixed at the same origin")
def mixed_origin():
    p12, port12 = start_server("rsa")
    port13 = free_port()
    p13 = subprocess.Popen(["openssl", "s_server", "-accept", f"127.0.0.1:{port13}", "-cert", f"{T}/rsa.pem", "-key", f"{T}/rsa.key",
                            "-tls1_3", "-HTTP", "-quiet"], cwd=T, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.PIPE)
    for _ in range(50):
        try: socket.create_connection(("127.0.0.1", port13), 0.2).close(); break
        except OSError: time.sleep(0.1)
    ls = socket.socket(); ls.bind(("127.0.0.1", 0)); ls.listen(16); relay_port = ls.getsockname()[1]
    lock = threading.Lock(); n = [0]
    def pipe(a, b):
        try:
            while (d := a.recv(65536)): b.sendall(d)
        except OSError: pass
        try: b.shutdown(socket.SHUT_WR)
        except OSError: pass
    def handle(c):
        with lock:
            which = n[0]; n[0] += 1
        target = port12 if which < 2 else port13
        try: s = socket.create_connection(("127.0.0.1", target))
        except OSError: c.close(); return
        threading.Thread(target=pipe, args=(c, s), daemon=True).start()
        threading.Thread(target=pipe, args=(s, c), daemon=True).start()
    def accept():
        while True:
            try: c, _ = ls.accept()
            except OSError: return
            threading.Thread(target=handle, args=(c,), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    e = dict(os.environ, FIRECRAWL_CLOUD="off")
    urls = [f"https://localhost:{relay_port}/index.html"] * 2
    r = subprocess.run([FCB, "scrape", *urls, "--markdown", "--timeout", "20000", "--tls12", "--ca-file", f"{T}/ca.pem"], capture_output=True, text=True, env=e, timeout=60)
    try: p12.kill(); p12.wait(); p13.kill(); p13.wait(); ls.close()
    except OSError: pass
    check("a known TLS 1.2 origin that starts speaking TLS 1.3 retries 1.3 and loses no page",
          r.returncode == 0 and r.stdout.count("hello") >= 2, f"rc={r.returncode} out={r.stdout[:120]!r} err={r.stderr[:300]!r} conns={n[0]}")
mixed_origin()

print("IPv6 loopback")
def ipv6_loopback():
    probe = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    try:
        probe.bind(("::1", 0)); port = probe.getsockname()[1]
    except OSError:
        probe.close(); print("  skip  IPv6 loopback is not available here"); return
    probe.close()
    k, c = mk("v6", cac.subject, cak, san=["localhost"], ip_san=["::1"]); save("v6", k, c)
    p = subprocess.Popen(["openssl", "s_server", "-accept", f"[::1]:{port}", "-cert", f"{T}/v6.pem", "-key", f"{T}/v6.key",
                          "-tls1_2", "-HTTP", "-quiet"], cwd=T, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.PIPE)
    try:
        for _ in range(50):
            try:
                q = socket.socket(socket.AF_INET6, socket.SOCK_STREAM); q.settimeout(0.2); q.connect(("::1", port)); q.close(); break
            except OSError: time.sleep(0.1)
        e = dict(os.environ, FIRECRAWL_CLOUD="off")
        r = subprocess.run([FCB, "scrape", f"https://[::1]:{port}/index.html", "--markdown", "--timeout", "15000",
                            "--tls12", "--ca-file", f"{T}/ca.pem"], capture_output=True, text=True, env=e, timeout=60)
        check("TLS 1.2 to IPv6 loopback [::1]", r.returncode == 0 and "hello" in r.stdout, f"rc={r.returncode} out={r.stdout[:80]!r} err={r.stderr[:240]!r}")
    finally:
        p.kill(); p.wait()
ipv6_loopback()

print("must be refused")
bad("expired certificate", "Expired", cert="expired")
bad("certificate not yet valid", "NotYetValid", cert="notyet")
bad("certificate for another host name", "NameMismatch", cert="wrongname")
bad("certificate from an authority we do not know", "UnknownIssuer", cert="unknownca")
bad("no extra CA given for a private CA", "UnknownIssuer", ca=None)
bad("ServerKeyExchange signature altered", "ServerKeyExchange signature", mode="flip_ske")
bad("certificate altered in transit", "tls1.2", mode="flip_cert")
bad("server Finished altered", "bad record MAC", mode="flip_finished")
bad("application data record altered", "bad record MAC", mode="flip_app", path="big.html")
bad("TLS 1.3 downgrade sentinel in ServerHello.random", "downgrade", mode="downgrade")
bad("server without secure renegotiation", "renegotiation", mode="strip_reneg")
bad("static-RSA suite only (no ECDHE)", "alert 40", args=["-cipher", "AES128-GCM-SHA256"])
bad("CBC suite only", "alert 40", args=["-cipher", "ECDHE-RSA-AES128-SHA"])
bad("server asks for a client certificate", "client certificate", args=["-Verify", "1", "-CAfile", f"{T}/ca.pem"])

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
