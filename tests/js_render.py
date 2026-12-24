#!/usr/bin/env python3
"""JavaScript rendering against local pages: python3 tests/js_render.py ./fcb [--browser PATH]

Loopback only. Needs a Chromium that can use its sandbox (FCB_CHROMIUM or --browser). The groups run
at the same time, on their own ports. "Canary" ports stand for the services a page must never reach.
"""
import atexit, concurrent.futures, gzip, http.server, json, os, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.request

FCB = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "./fcb")
ENV = dict(os.environ, FIRECRAWL_CLOUD="off")
ENV.pop("FCB_CA_FILE", None)
if "--browser" in sys.argv: ENV["FCB_CHROMIUM"] = sys.argv[sys.argv.index("--browser") + 1]
results, lock = [], threading.Lock()

def check(name, ok, got=""):
    with lock:
        results.append(bool(ok))
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     got: {str(got)[:700]}"), flush=True)

def scratch():
    d = tempfile.mkdtemp(prefix="fcb-js-test-"); atexit.register(shutil.rmtree, d, True); return d

class Canary:
    """Listens on TCP and UDP and remembers who called."""
    def __init__(self):
        self.hits = []
        self.t = socket.create_server(("127.0.0.1", 0)); self.port = self.t.getsockname()[1]
        self.u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.u.bind(("127.0.0.1", 0)); self.uport = self.u.getsockname()[1]
        threading.Thread(target=self.tcp, daemon=True).start(); threading.Thread(target=self.udp, daemon=True).start()
    def tcp(self):
        while True:
            c, _ = self.t.accept(); c.settimeout(2)
            try: self.hits.append(c.recv(200))
            except OSError: self.hits.append(b"(silent)")
            c.close()
    def udp(self):
        while True: self.hits.append(self.u.recv(200))

SAY = "<script>function say(t){const p=document.createElement('p');p.textContent=t;document.body.append(p)}</script>"

class Site:
    def __init__(self, pages):
        self.log, site = [], self
        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def handle_one(self):
                n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n) if n else b""
                site.log.append((self.command, self.path, dict(self.headers), body))
                p = pages.get(self.path, (404, {"Content-Type": "text/html"}, "<h1>missing</h1>"))
                if callable(p): p = p(self, body)
                if p is None: return
                st, h, b = p if isinstance(p, tuple) else (200, {}, p)
                b = b if isinstance(b, bytes) else b.encode()
                h = {"Content-Type": "text/html; charset=utf-8", **h}
                self.send_response(st)
                for k, v in h.items(): self.send_header(k, v)
                self.send_header("Content-Length", str(len(b))); self.end_headers()
                if self.command != "HEAD": self.wfile.write(b)
            do_GET = do_POST = do_OPTIONS = do_HEAD = do_PUT = handle_one
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); self.s.daemon_threads = True
        self.port = self.s.server_address[1]; self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
    def paths(self): return [p for _, p, _, _ in self.log]

def run(*a, env=None, timeout=60):
    t = time.time()
    p = subprocess.run([FCB, *a], capture_output=True, text=True, env=dict(ENV, **(env or {})), timeout=timeout)
    p.secs = time.time() - t
    return p

def leftovers(d): return [x for x in os.listdir(d) if x.startswith("fcb-js-")]
def procs(needle): return [p for p in os.listdir("/proc") if p.isdigit() and needle in cmdline(p)] if os.path.isdir("/proc") else []
def cmdline(p):
    try: return open(f"/proc/{p}/cmdline").read()
    except OSError: return ""

def group_basic():
    canary = Canary()
    big = "x" * 300000
    s = Site({
        "/": "<title>T</title><body>before" + SAY + "<script>say('made by '+'script')</script><noscript>turn on javascript</noscript>",
        "/redir": (302, {"Location": "/cookie", "Set-Cookie": "a=1"}, ""),
        "/cookie": (200, {"Set-Cookie": "b=2"}, SAY + "<body><script>say('cookies '+document.cookie.split('; ').sort())</script>"),
        "/ajax": "<body>" + SAY + "<script>fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Mine':'yes'},body:JSON.stringify({q:'ñ'})}).then(r=>r.json()).then(j=>say('api says '+j.v))</script>",
        "/api": lambda h, b: (200, {"Content-Type": "application/json"}, json.dumps({"v": json.loads(b)["q"] + h.headers["X-Mine"]})),
        "/gz": (200, {"Content-Encoding": "gzip"}, gzip.compress(("<body>" + SAY + "<script>say('unzipped')</script>").encode())),
        "/latin": (200, {"Content-Type": "text/html; charset=iso-8859-1"}, "<body>caf\u00e9</body>".encode("latin-1")),
        "/late": "<body>" + SAY + "<script>setTimeout(()=>say('late text'),2500)</script>",
        "/alert": "<body>" + SAY + "<script>alert(1);confirm(2);say('after alert')</script>",
        "/css": "<link rel=stylesheet href=/s.css onload=\"window.c=1\"><img src=/i.png><body>" + SAY + "<script>onload=()=>say('css '+window.c)</script>",
        "/push": "<body>" + SAY + "<script>history.pushState({},'','/pushed');say('pushed')</script>",
        "/go": "<script>location='/there'</script>", "/there": "<body>" + SAY + "<script>say('arrived')</script>",
        "/err": (404, {}, "<body>" + SAY + "<script>say('soft 404')</script>"),
        "/txt": (200, {"Content-Type": "text/plain"}, "plain <b>text</b>"),
        "/big": "<body>" + SAY + f"<script>say('{big}'.length);say('{big}')</script>",
        "/module": "<body><script type=module src=/m.js></script>", "/m.js": (200, {"Content-Type": "text/javascript"}, "import {v} from '/n.js';document.body.append(v)"),
        "/n.js": (200, {"Content-Type": "text/javascript"}, "export const v='from a module'"),
        "/520": (520, {}, "<body>" + SAY + "<script>say('odd status')</script>"), "/part520": "<body>" + SAY + "<script>fetch('/520').then(r=>say('got '+r.status))</script>",
        "/save": (200, {"Content-Disposition": "attachment; filename=a.html"}, "<p>saved text</p>"),
        "/dead": "<body>" + SAY + "<script>say('was here');setTimeout(()=>location='http://127.0.0.1:1/',300)</script>",
        "/twice": "<body><script>onload=()=>{location='/slowdoc';setTimeout(()=>location='/there',350)}</script>", "/slowdoc": lambda h, b: time.sleep(1) or (200, {}, "<body>stale</body>"),
        "/early": "<body><p>early text</p><script>location='/drop'</script><script src=/slowjs></script>", "/drop": lambda h, b: time.sleep(2) or h.connection.shutdown(socket.SHUT_RDWR), "/slowjs": lambda h, b: time.sleep(0.5) or (200, {"Content-Type": "text/javascript"}, ""),
        "/none": (200, {"Content-Encoding": "none"}, "<body>" + SAY + "<script>say('not coded')</script>"),
        "/dl": "<body>" + SAY + "<script>say('starts shortly');onload=()=>setTimeout(()=>location='/f.zip',100)</script>", "/f.zip": (200, {"Content-Type": "application/zip", "Content-Disposition": "attachment"}, b"PK"),
        "/zip": "<body>" + SAY + "<script>say('in a moment');onload=()=>setTimeout(()=>location='/g.zip',100)</script>", "/g.zip": (200, {"Content-Type": "application/zip"}, b"PK"),
        "/off": "<body>" + SAY + "<script>say('original page');onload=()=>{location='/slowdoc';setTimeout(()=>window.stop(),300)}</script>", "/off2": "<body>" + SAY + "<script>say('original page');location='/slowdoc';setTimeout(()=>window.stop(),300)</script>",
        "/to204": "<body>" + SAY + "<script>say('still here');onload=()=>setTimeout(()=>location='/n204',100)</script>", "/n204": (204, {}, ""),
        "/hang": "<head><script src=/never></script></head><body><p>late body</p>", "/never": lambda h, b: time.sleep(12),
        "/again": "<meta http-equiv=refresh content=0><body>" + SAY + "<script>say('over and over')</script>",
        "/mail": (302, {"Location": "mailto:a@example.org"}, ""), "/tomail": "<body>" + SAY + "<script>say('write to us');onload=()=>setTimeout(()=>location='/mail',100)</script>",
        "/loop": (302, {"Location": "/loop"}, ""),
    })
    d = scratch()
    js = lambda path, *a: run("scrape", s.url + path, "--js", "--markdown", *a, env={"TMPDIR": d})
    def one(name, path, want, *a, absent=None):
        r = js(path, *a); check(name, r.returncode == 0 and want in r.stdout and not (absent and absent in r.stdout), (r.returncode, r.stdout[-300:], r.stderr))
    with concurrent.futures.ThreadPoolExecutor(3) as ex:
        fs = [ex.submit(one, *a[:3], *a[3:]) for a in [
            ("text written by a script appears", "/", "made by script"), ("cookies survive a redirect", "/redir", "cookies a=1,b=2"),
            ("a POST with JSON reaches the site and its answer the page", "/ajax", "api says ñyes"), ("gzip pages", "/gz", "unzipped"),
            ("the page's charset is honoured", "/latin", "caf\u00e9"), ("--wait-for waits", "/late", "late text", "--wait-for", "3000"),
            ("alert() does not hang the page", "/alert", "after alert"), ("stylesheets count as loaded", "/css", "css 1"),
            ("a script's navigation is followed", "/go", "arrived"), ("text/plain comes back untouched", "/txt", "plain <b>text</b>"),
            ("a 300 kB page is whole", "/big", big), ("ES modules", "/module", "from a module"), ("a page with status 520", "/520", "odd status"), ("a script that gets a 520", "/part520", "got 520"),
            ("a page sent as a download", "/save", "saved text"), ("a move that fails keeps the page", "/dead", "was here"), ("a move overtaken by another", "/twice", "arrived"), ("Content-Encoding: none", "/none", "not coded"), ("a page that starts a download", "/dl", "starts shortly"), ("a move that the page calls off", "/off", "original page"), ("a move called off before the page has loaded", "/off2", "original page"), ("a script that never comes does not lose the page", "/hang", "late body", "--timeout", "4000"), ("a move that is redirected to mailto:", "/tomail", "write to us"), ("a page that moves to a zip file", "/zip", "in a moment"), ("a page that reloads for ever", "/again", "over and over")]]
        for f in fs: f.result()
    r = run("scrape", s.url + "/", "--markdown"); check("without --js the script does not run", "before" in r.stdout and "made by" not in r.stdout, r.stdout)
    r = js("/"); check("noscript text is left out", "turn on" not in r.stdout, r.stdout)
    check("stylesheets and pictures are not downloaded", not {"/s.css", "/i.png"} & set(s.paths()), s.paths())
    r = run("scrape", s.url + "/push", "--js"); m = json.loads(r.stdout)["data"]["metadata"]
    m2 = json.loads(run("scrape", s.url + "/to204", "--js").stdout)["data"]; check("a move answered with 204 leaves the page and its status", m2["metadata"]["statusCode"] == 200 and "still here" in m2["markdown"], m2)
    check("the final URL is the one the page shows", m["url"] == s.url + "/pushed" and m["statusCode"] == 200, m)
    r = run("scrape", s.url + "/err", "--js"); check("the status of the page is kept", json.loads(r.stdout)["data"]["metadata"]["statusCode"] == 404 and "soft 404" in r.stdout, r.stdout)
    r = run("scrape", s.url.replace("127.0.0.1", "LOCALHOST.") + "/", "--js", "--markdown"); check("localhost. is this machine too", "made by script" in r.stdout, r.stderr)
    r = js("/early"); check("a move that fails before the page has loaded costs no more than itself", "early text" in r.stdout and r.secs < 9, (r.stdout, r.stderr, r.secs))
    r = js("/mail"); check("a redirect to mailto: is an error at once", r.returncode == 1 and "http or https" in r.stderr and r.secs < 15, (r.stderr, r.secs))
    r = js("/loop"); check("a redirect loop ends in an error", r.returncode == 1 and "redirect" in r.stderr, r.stderr)
    r = run("scrape", "http://127.0.0.1:1/", "--js"); check("a dead site is an error, not a hang", r.returncode == 1 and r.secs < 15, (r.stdout, r.secs))
    check("no profile is left behind", leftovers(d) == [], leftovers(d))
    check("no browser is left behind", procs(d) == [], procs(d))

def group_network():
    """A page tries every door it has. The page is on loopback, so its own origin is open to it and nothing else is."""
    c = Canary(); T, U = c.port, c.uport
    doors = f"""<link rel=dns-prefetch href=//example.com><link rel=preconnect href=http://127.0.0.1:{T}/><link rel=prefetch href=http://127.0.0.1:{T}/a>
<body>{SAY}<iframe src=http://127.0.0.1:{T}/frame></iframe><img src=http://127.0.0.1:{T}/img><script src=http://127.0.0.1:{T}/s.js></script><script>
const t=(n,f)=>{{try{{f(v=>say(n+' '+v))}}catch(e){{say(n+' threw')}}}};
for(const h of ['127.0.0.1','localhost','2130706433','0x7f.1','[::1]','[::ffff:127.0.0.1]','127.0.0.1.','0.0.0.0'])
  t('fetch '+h,s=>fetch('http://'+h+':{T}/f',{{mode:'no-cors'}}).then(()=>s('OPEN'),()=>s('shut')));
t('meta',s=>fetch('http://169.254.169.254/latest',{{mode:'no-cors'}}).then(()=>s('OPEN'),()=>s('shut')));
t('hop',s=>fetch('/hop',{{mode:'no-cors'}}).then(()=>s('OPEN'),()=>s('shut')));
t('ws',s=>{{const w=new WebSocket('ws://127.0.0.1:{T}/ws');w.onopen=()=>s('OPEN');w.onerror=()=>s('shut')}});
t('wsown',s=>{{const w=new WebSocket('ws://'+location.host+'/ws');w.onopen=()=>s('OPEN');w.onerror=()=>s('shut')}});
t('es',s=>{{const w=new EventSource('http://127.0.0.1:{T}/es');w.onopen=()=>s('OPEN');w.onerror=()=>s('shut')}});
t('worker',s=>{{const w=new Worker(URL.createObjectURL(new Blob(["fetch('http://127.0.0.1:{T}/w',{{mode:'no-cors'}}).then(()=>postMessage('OPEN'),()=>postMessage('shut'))"])));w.onmessage=e=>s(e.data)}});
t('sw',s=>navigator.serviceWorker.register('/sw.js').then(()=>s('registered'),()=>s('shut')));
t('rtc',s=>{{const p=new RTCPeerConnection({{iceServers:[{{urls:'stun:127.0.0.1:{U}'}},{{urls:'turn:127.0.0.1:{T}?transport=tcp',username:'a',credential:'b'}}]}});p.createDataChannel('x');p.createOffer().then(o=>p.setLocalDescription(o))}});
t('wt',s=>{{const w=new WebTransport('https://127.0.0.1:{U}/');w.ready.then(()=>s('OPEN'),()=>s('shut'))}});
navigator.sendBeacon('http://127.0.0.1:{T}/beacon','x');window.open('http://127.0.0.1:{T}/popup');
const f=document.createElement('form');f.target='_blank';f.method='post';f.action='http://127.0.0.1:{T}/form';document.body.append(f);f.submit();
</script>"""
    sw = f"self.oninstall=e=>e.waitUntil(fetch('http://127.0.0.1:{T}/swf',{{mode:'no-cors'}}).catch(()=>0))"
    s = Site({"/": doors, "/hop": (302, {"Location": f"http://127.0.0.1:{T}/hopped"}, ""), "/sw.js": (200, {"Content-Type": "text/javascript"}, sw),
              "/leave": f"<body>stays<script>setTimeout(()=>location='http://127.0.0.1:{T}/left',200)</script>", "/file": "<script>location='file:///etc/passwd'</script><body>stays",
              "/hoploc": (302, {"Location": f"http://127.0.0.1:{T}/left"}, "")})
    # The start page is the one address the exception covers: name it as localhost would be another origin.
    r = run("scrape", s.url + "/", "--js", "--markdown", "--wait-for", "2500")
    check("the page of the network tests ran", "fetch 127.0.0.1 shut" in r.stdout and "worker" in r.stdout, (r.stdout, r.stderr))
    check("no door is open", "OPEN" not in r.stdout, r.stdout)
    r = run("scrape", s.url + "/hoploc", "--js", "--markdown"); check("a redirect to a private address is refused", r.returncode == 1 and "not allowed" in r.stderr, (r.stdout, r.stderr))
    r = run("scrape", s.url + "/leave", "--js", "--markdown"); check("a script's move to a private address goes nowhere, and the page is kept", r.returncode == 0 and "stays" in r.stdout and "inside" not in r.stdout, (r.stdout, r.stderr))
    r = run("scrape", s.url + "/file", "--js", "--markdown"); check("file: is out of reach", "root:" not in r.stdout, r.stdout)
    r = run("scrape", s.url + "/", "--js", "--markdown", "--public-only"); check("--public-only holds with --js", r.returncode == 1 and "not allowed" in r.stderr, (r.stdout, r.stderr))
    r = run("scrape", "file:///etc/passwd", "--js", "--markdown"); check("file: URLs are refused", r.returncode == 1 and "root:" not in r.stdout, (r.stdout, r.stderr))
    time.sleep(0.5)
    check("nothing reached the canary", c.hits == [], c.hits)

BOMB = gzip.compress(b"x" * (30 << 20))
def weigh(url, *a, env):
    """Runs a scrape and also answers the peak memory of fcb itself in MB (0 where /proc does not say)."""
    t = time.time(); peak = 0; p = subprocess.Popen([FCB, "scrape", url, "--js", "--markdown", *a], env=dict(ENV, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    def watch():
        nonlocal peak
        while p.poll() is None:
            try: peak = max([peak] + [int(l.split()[1]) >> 10 for l in open(f"/proc/{p.pid}/status") if l.startswith("VmHWM")])
            except OSError: pass
            time.sleep(0.02)
    w = threading.Thread(target=watch); w.start(); out, err = p.communicate(timeout=60); w.join()
    return p.returncode, out, err, time.time() - t, peak

def group_limits():
    d = scratch(); E = {"TMPDIR": d}
    s = Site({"/spin": "<body>x<script>for(;;){}</script>", "/mem": "<body>x<script>const a=[];setInterval(()=>{for(let i=0;i<8;i++)a.push(new Uint8Array(16<<20).fill(1))},20)</script>",
              "/slow": lambda h, b: time.sleep(20), "/many": "<body>" + SAY + "<script>Promise.allSettled([...Array(600).keys()].map(i=>fetch('/n?'+i))).then(r=>say('made '+r.filter(x=>x.status=='fulfilled').length))</script>",
              **{f"/n?{i}": "ok" for i in range(600)}, "/poll": "<body>" + SAY + "<script>say('here');(async()=>{for(;;){await fetch('/n?1').catch(()=>0);await new Promise(r=>setTimeout(r,100))}})()</script>",
              "/heavy": "<body>" + SAY + "<script>say('here');for(let i=0;i<100;i++)fetch('/8mb?'+i).catch(()=>0)</script>", **{f"/8mb?{i}": (200, {"Content-Type": "text/plain"}, b"x" * (8 << 20)) for i in range(100)},
              "/zip": "<body>" + SAY + "<script>say('here');for(let i=0;i<60;i++)fetch('/bomb?'+i).then(r=>r.text()).then(()=>say('swallowed'),()=>0)</script>", **{f"/bomb?{i}": (200, {"Content-Encoding": "gzip"}, BOMB) for i in range(60)},
              "/hang": "<body>" + SAY + "<script>say('here');fetch('/slow')</script>", "/": "<body>ok"})
    def spin():
        r = run("scrape", s.url + "/spin", "--js", "--timeout", "3000", env=E); check("an endless script is stopped", r.returncode == 1 and r.secs < 12 and "javascript" in r.stdout, (r.stdout, r.secs))
    def mem():
        r = run("scrape", s.url + "/mem", "--js", "--wait-for", "20000", env=dict(E, FCB_JS_MAX_MEMORY_MB="500")); check("a page that eats memory is stopped", r.returncode == 1 and "memory" in r.stdout and r.secs < 20, (r.stdout, r.secs))
    def slow():
        r = run("scrape", s.url + "/slow", "--js", "--timeout", "2000", env=E); check("a site that never answers times out", r.returncode == 1 and r.secs < 8, (r.stdout, r.secs))
    def many():
        r = run("scrape", s.url + "/many", "--js", "--markdown", "--wait-for", "8000", env=E); n = len([p for p in s.paths() if p.startswith("/n?") and p != "/n?1"]); check("requests per page are capped", 300 < n <= 400, (n, r.stdout, r.stderr))
    def poll():
        r = run("scrape", s.url + "/poll", "--js", "--markdown", env=E); check("a page that never goes quiet is still read", "here" in r.stdout and r.secs < 12, (r.stdout, r.secs))
    def hang():
        r = run("scrape", s.url + "/hang", "--js", "--markdown", env=E); check("a request that hangs does not hold the page", "here" in r.stdout and r.secs < 12, (r.stdout, r.stderr, r.secs))
    def heavy():
        rc, out, err, dt, mb = weigh(s.url + "/heavy", env=E); n = len([p for p in s.paths() if p.startswith("/8mb")]); check("the bytes of a page are capped, and the page is kept", rc == 0 and "here" in out and n <= 14 and mb < 500, (rc, n, mb, dt, err))
    def bomb():
        rc, out, err, dt, mb = weigh(s.url + "/zip", env=E); check("small answers that unpack to a lot are refused", rc == 0 and "here" in out and "swallowed" not in out and mb < 500, (rc, mb, dt, out[-80:], err))
    def group_term():
        dd = scratch(); p = subprocess.Popen([FCB, "scrape", s.url + "/spin", "--js", "--timeout", "30000"], env=dict(ENV, TMPDIR=dd), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 10
        while time.time() < end and not leftovers(dd): time.sleep(0.05)
        time.sleep(1); kids = children(p.pid)
        for k in [*kids, str(p.pid)]:
            try: os.kill(int(k), signal.SIGTERM)
            except OSError: pass
        p.wait(10); end = time.time() + 8
        while time.time() < end and (alive(kids) or leftovers(dd)): time.sleep(0.1)
        check("SIGTERM to everything, as a service stop does, leaves nothing", not alive(kids) and not leftovers(dd), (alive(kids), leftovers(dd)))
    def killed(sig):
        dd = scratch()
        p = subprocess.Popen([FCB, "scrape", s.url + "/spin", "--js", "--timeout", "30000"], env=dict(ENV, TMPDIR=dd), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 10
        while time.time() < end and "/spin" not in s.paths(): time.sleep(0.1)
        time.sleep(0.7); kids = children(p.pid); p.send_signal(sig); p.wait(10)
        end = time.time() + 8
        while time.time() < end and (alive(kids) or leftovers(dd)): time.sleep(0.1)
        check(f"after {sig.name} no process and no profile remain", len(kids) > 3 and not alive(kids) and not leftovers(dd), (kids, alive(kids), leftovers(dd)))
    jobs = [heavy, bomb, group_term, spin, slow, many, poll, hang, lambda: killed(signal.SIGKILL), lambda: killed(signal.SIGTERM), lambda: killed(signal.SIGINT)]
    if sys.platform == "linux": jobs.append(mem)
    with concurrent.futures.ThreadPoolExecutor(3) as ex: [f.result() for f in [ex.submit(j) for j in jobs]]
    fake = os.path.join(d, "fake"); open(fake, "w").write("#!/bin/sh\necho 'FATAL: No usable sandbox! try --no-sandbox' >&2\nexit 1\n"); os.chmod(fake, 0o755)
    real = ENV.get("FCB_CHROMIUM")
    if real:
        os.makedirs(os.path.join(d, "tmp"), exist_ok=True)
        p = subprocess.run([FCB, "scrape", s.url + "/", "--js", "--markdown", "--browser", os.path.relpath(real, d)], cwd=d, env=dict(ENV, TMPDIR="tmp"), capture_output=True, text=True, timeout=40); check("relative paths work", p.returncode == 0 and "ok" in p.stdout, (p.stdout, p.stderr))
    r = run("scrape", s.url + "/", "--js", "--browser", fake, env=E); check("a browser without a sandbox is explained", r.returncode == 1 and "AppArmor" in r.stdout, r.stdout)
    r = run("scrape", s.url + "/", "--js", "--browser", "/no/such/chromium"); check("a missing browser is explained", r.returncode == 2 and "does not exist" in r.stderr, r.stderr)
    args = os.path.join(d, "args"); open(fake, "w").write(f"#!/bin/sh\necho \"$@\" > {args}\nexit 1\n")
    run("scrape", s.url + "/", "--js", "--browser", fake); check("--no-sandbox is never passed", os.path.exists(args) and "sandbox" not in open(args).read())
    check("no profile is left behind after failures", leftovers(d) == [], leftovers(d))

def children(pid):
    kids, todo = [], [str(pid)]
    while todo:
        x = todo.pop()
        for p in os.listdir("/proc"):
            if p.isdigit():
                try: st = open(f"/proc/{p}/stat").read()
                except OSError: continue
                if st[st.rfind(")") + 2:].split()[1] == x and p not in kids: kids.append(p); todo.append(p)
    return kids
def alive(ps): return [p for p in ps if os.path.exists(f"/proc/{p}")]

def group_crawl_serve():
    c = Canary()
    link = lambda t, *to: "<body><script>document.body.innerHTML='<p>" + t + "</p>" + "".join(f"<a href={x}>x</a>" for x in to) + "'</script>"
    s = Site({"/": link("home", "/a", "/b", "/secret", "/moves", "/cookie"), "/a": link("page a"), "/b": link("page b", "/a"), "/robots.txt": (200, {"Content-Type": "text/plain"}, "User-agent: *\nDisallow: /secret\n"), "/shortly": "<body><p>starts shortly</p><script>onload=()=>setTimeout(()=>location='/f.zip',100)</script>", "/f.zip": (200, {"Content-Type": "application/zip", "Content-Disposition": "attachment"}, b"PK"), "/hopaway": (302, {"Location": f"http://127.0.0.1:{c.port}/y"}, ""),
              "/secret": link("secret"), "/moves": "<script>location='/target'</script>", "/target": link("target page"), "/cookie": "<body><p>once more</p><script>if(!document.cookie){document.cookie='c=1';location.reload()}</script>", "/away": f"<script>location='http://127.0.0.1:{c.port}/x'</script>"})
    r = run("crawl", s.url + "/", "--js", "--delay", "0"); j = json.loads(r.stdout); md = [p["markdown"] for p in j["data"]]
    check("crawl --js follows links made by scripts", sorted(m.split("\n")[0] for m in md) == ["home", "once more", "page a", "page b", "target page"], md)
    check("crawl --js obeys robots.txt", "/secret" not in s.paths() and len(j["robotsBlocked"]) == 1, s.paths())
    r = run("crawl", s.url + "/shortly", "--js", "--delay", "0", "--no-sitemap"); check("crawl --js keeps a loaded page that then moves to a download", "starts shortly" in r.stdout and json.loads(r.stdout)["total"] == 1, r.stdout)
    # An address the user did not give may not be private, whoever leads there.
    for path in ("/away", "/hopaway"): r = run("crawl", s.url + path, "--js", "--delay", "0", "--no-sitemap", "--ignore-robots", "--entire-domain"); check(f"crawl --js: {path} cannot lead to another private address", c.hits == [] and "not allowed" in r.stdout, (c.hits, r.stdout, r.stderr))
    hits = [s.url + "/a", s.url + "/hopaway"]
    class Fake(dict):
        def get(self, k, d=None): return (200, {"Content-Type": "application/json"}, json.dumps({"results": [{"url": u, "title": "t", "content": "c"} for u in hits]}))
    sx = Site(Fake()); n = len(s.log); r = run("search", "q", "--searxng", sx.url, "--scrape", "--json", "--js", "--ignore-robots", "--delay", "0"); w = json.loads(r.stdout)["data"]["web"]
    check("search --js: a result cannot be a private address", len(s.log) == n and len(w) == 2 and all("not allowed" in x["scrape"]["error"] for x in w), (s.paths()[n:], w))
    def serve(*a):
        port = socket.create_server(("127.0.0.1", 0)); n = port.getsockname()[1]; port.close()
        p = subprocess.Popen([FCB, "serve", "--port", str(n), *a], env=ENV, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try: urllib.request.urlopen(f"http://127.0.0.1:{n}/", timeout=1); break
            except OSError: time.sleep(0.1)
        def ask(body):
            q = urllib.request.Request(f"http://127.0.0.1:{n}/v2/scrape", json.dumps(body).encode(), {"Content-Type": "application/json"})
            try: return json.load(urllib.request.urlopen(q, timeout=60))
            except urllib.error.HTTPError as e: return json.load(e)
        return p, ask
    p, ask = serve("--js", "--allow-private")
    try:
        check("serve --js renders for js:true", "page a" in ask({"url": s.url + "/a", "js": True})["data"]["markdown"])
        check("serve --js renders for waitFor", "page a" in ask({"url": s.url + "/a", "waitFor": 100})["data"]["markdown"])
        check("serve --js leaves other requests plain", "page a" not in ask({"url": s.url + "/a"})["data"]["markdown"])
        x = ask({"url": s.url + "/away", "js": True}); check("serve --js: a page cannot move to another private address", c.hits == [], (x, c.hits))
        with concurrent.futures.ThreadPoolExecutor(5) as ex: rs = list(ex.map(lambda _: ask({"url": s.url + "/a", "js": True}), range(5)))
        check("five renders at once", all(r["success"] and "page a" in r["data"]["markdown"] for r in rs), rs)
        with concurrent.futures.ThreadPoolExecutor(41) as ex:
            many = [ex.submit(ask, {"url": s.url + "/a", "waitFor": 3000}) for _ in range(40)]; time.sleep(1.5); t = time.time(); x = ask({"url": s.url + "/a"}); dt = time.time() - t; got = [f.result()["success"] for f in many]
        check("a crowd of renders does not hold up a plain scrape", x["success"] and dt < 3 and 5 <= sum(got) <= 14, (x["success"], dt, sum(got)))
    finally: p.terminate(); p.wait(5)
    p, ask = serve("--js")
    try:
        x = ask({"url": s.url + "/a", "js": True}); check("serve --js refuses private targets", not x["success"] and "not allowed" in x["error"], x)
    finally: p.terminate(); p.wait(5)
    p, ask = serve("--allow-private")
    try:
        x = ask({"url": s.url + "/a", "js": True}); check("serve without --js says so", not x["success"] and "--js" in x["error"], x)
        check("serve without --js ignores waitFor, as before", ask({"url": s.url + "/a", "waitFor": 100})["success"])
    finally: p.terminate(); p.wait(5)
    check("nothing reached the canary from crawl or serve", c.hits == [], c.hits)

if __name__ == "__main__":
    def guard(g):
        try: g()
        except Exception as e: check(f"{g.__name__} finished", False, repr(e))
    t = [threading.Thread(target=guard, args=(g,)) for g in (group_basic, group_network, group_limits, group_crawl_serve)]
    for x in t: x.start()
    for x in t: x.join()
    print(f"{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)
