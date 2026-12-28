# fcb guide

[Overview and downloads](README.md) · [Commands](#use) · [Cloud fallback](#firecrawl-cloud-fallback) · [Safety](#safety) · [Limits](#limits) · [Source build](#build-from-source)

## Use

Start with public URLs. The examples disable cloud retries for this terminal session.

```sh
export FIRECRAWL_CLOUD=off
./fcb scrape https://example.com                 # Firecrawl JSON: {"success":true,"data":{"markdown":...,"metadata":{...}}}
./fcb scrape https://example.com --markdown      # just the markdown
./fcb scrape https://example.com https://example.org   # several pages: a JSON array of envelopes
./fcb scrape https://example.com --full-page     # keep nav, header, footer and asides

./fcb crawl https://docs.firecrawl.dev/ --limit 100 --out docs   # one markdown file per page, an index on stdout
./fcb crawl https://example.com --max-depth 2 --entire-domain --concurrency 32
./fcb map https://docs.firecrawl.dev/ --search scrape --limit 50  # {"success":true,"links":[...]}

./fcb serve --port 3002                          # POST /v2/scrape (and /v1/scrape) on 127.0.0.1
```

Flags follow Local's: `--limit` (crawl 100, map 5000), `--max-depth`, `--entire-domain`, `--concurrency` (8, max 64), `--out`, `--ignore-robots`, `--timeout MS`, `--public-only`, `--ca-file FILE` (see [Extra certificate authorities](#extra-certificate-authorities)).

`crawl` runs `--concurrency` workers. Each one fetches a page, converts it and queues its links, and pages come back in queue order. `--out` writes `0001-docs.firecrawl.dev_page.md` files with `url` and `title` front matter, the same names Local uses. Without `--out` it prints one JSON document with every page.

`map` lists subdomains too. The [Public Suffix List](https://publicsuffix.org/) decides where a site ends, as in Local: `docs.example.co.uk` belongs to `example.co.uk`, but `someone.github.io` and `another.github.io` are separate sites.

`serve` runs up to 32 scrapes at once and answers the Firecrawl SDKs. With the Python SDK:

```python
from firecrawl import Firecrawl
fc = Firecrawl(api_key="fc-local", api_url="http://127.0.0.1:3002")
print(fc.scrape("https://example.com/").markdown[:200])
```

## Firecrawl Cloud fallback

By default, `scrape` and `serve` can retry a page through Firecrawl Cloud after a connection failure, a bot check, or a response that fcb can't parse locally, such as a PDF. Cloud results carry `"source": "firecrawl-cloud"`. `crawl` and `map` don't use that fallback.

| Variable | Effect |
|---|---|
| `FIRECRAWL_CLOUD=off` | Never call the cloud. Unset means on, as in Local. |
| `FIRECRAWL_API_KEY` | A cloud retry can use your account's credits. Without a key, the request is subject to keyless access limits. |
| `FIRECRAWL_API_URL` | Cloud endpoint (default `https://api.firecrawl.dev`). Use only an HTTPS endpoint you trust. |

The cloud request includes the full URL (including query parameters), Markdown format, `onlyMainContent`, the fcb origin and version, and your API key as a bearer token if set. Don't use signed links, credentials or private data. Set `FIRECRAWL_CLOUD=off` before starting the CLI or server to keep requests local to your machine and the target site.

fcb doesn't send these to the cloud: a private, loopback or link-local address, a name that resolves to one, a name without a dot, or an ending such as `.local`, `.internal` or `.lan`. You get the local result or error instead. Any other company host name can still be sent when the page fails locally, such as one that doesn't resolve because your VPN is off, or one with a public address. Set `FIRECRAWL_CLOUD=off` if that matters.

## Safety

- Cloud metadata and link-local addresses (169.254.0.0/16, 100.100.100.200, fe80::/10, and their IPv4-mapped forms) are always refused, after DNS resolution.
- `serve` listens on 127.0.0.1 only and has no client authentication. Don't expose it to the network. It refuses localhost and private network targets unless you pass `--allow-private`, and requests that come from a web page: an `Origin` or `Host` that is not this machine gets a 403. `--allowed-host NAME` (repeatable) accepts one more name, for a container that calls `host.docker.internal` or a reverse proxy that passes its own `Host`.
- On the command line, `scrape`, `crawl` and `map` can reach your LAN, as Local's do. `--public-only` turns that off.
- **Markdown from a page is still untrusted.** The links fcb writes lead only to `http`, `https`, `mailto` and `tel` addresses, its images only to `http` and `https`, and neither an address nor brackets in a link's text can end the link early. The rest is the page's own words, as in Local: text that is itself Markdown or HTML comes through as written, and so do pages served as plain text or Markdown. Sanitize it before you render it.
- A sitemap on another site, such as a CDN, is read only over https and never from a private address, whoever names it: robots.txt, a redirect or a sitemap index. The pages it lists are crawled only if they are on the site you asked for.
- **Certificates on macOS** are checked against Mozilla's CA list, compiled in as of Dec 3, 2026 (`roots.blood`). This skips the system Keychain, which is slow to read. If a site's CA is not on that list, fcb tries again with the Keychain. Two things follow: a CA you marked as distrusted in the Keychain is still trusted if Mozilla lists it, and the list only changes when fcb is rebuilt. `FCB_KEYCHAIN=1` uses only the Keychain and cannot be combined with extra CA files (`--ca-file`/`FCB_CA_FILE`), refused at startup. The fallback has a unit test with a stand-in, not a test against a real Keychain-only CA; the TLS 1.2 unknown-issuer retry against the same outer roots is also unit-tested with stub roots, not on a Mac.

## Extra certificate authorities

`--ca-file FILE` (repeatable) or `FCB_CA_FILE` adds certificate authorities to the trusted ones. Use it for servers that send an incomplete chain (a missing intermediate). The file must be a PEM bundle holding at least one certificate; a missing, empty or non-PEM file stops the run. The extra certificates are never a replacement: they are appended to the roots already trusted (the system store, or on macOS the compiled-in Mozilla list and the Keychain fallback). A bundle added to repair one server is trusted as an anchor **for every host and every TLS connection, including the Firecrawl cloud request**: keep the file short.

In `FCB_CA_FILE` several files are separated by `:` on Unix and by `;` on Windows, because a Windows path such as `C:\certs\ca.pem` contains a colon of its own. `--ca-file` can be given as many times as needed on every system.

## TLS 1.2 fallback (opt-in)

TLS 1.2 is **off by default**. With `--tls12` (any command), a request that fails because the server refuses TLS 1.3 (`handshake_failure`, `protocol_version` or a connection cut during ServerHello) is repeated over TLS 1.2 in `tls12.blood`, `tls12_conn.blood` and `fetch12.blood`. Certificate and timeout failures never fall back; they are reported as they are.

- Suites: ECDHE-{RSA,ECDSA} with AES-128-GCM, AES-256-GCM, ChaCha20-Poly1305; groups X25519, P-256, P-384. No CBC, RC4 or static RSA.
- Required: extended_master_secret and secure renegotiation (RFC 7627, RFC 5746). `--tls12-no-ems DOMAIN` (repeatable, or `FCB_TLS12_NO_EMS=a.org,b.org`) accepts servers of that domain and its subdomains without extended_master_secret; the error names the host when it is needed. There is no session resumption, renegotiation or client certificate support.
- Certificate chain, expiry, host name and the ServerKeyExchange signature are checked as for TLS 1.3 (`pkg/tls`). `--ca-file` and the system roots apply to both versions. A `ServerHello.random` carrying the TLS 1.3 downgrade sentinel aborts, and the fallback ClientHello sends `TLS_FALLBACK_SCSV`.
- Origins that needed TLS 1.2 are remembered for the run. If a remembered origin later fails over TLS 1.2, that same request is tried once more over TLS 1.3 before it fails, so a site that mixes TLS 1.2 and TLS 1.3 backends at one address does not lose pages.
- Requests carrying credentials (`Authorization`, `Proxy-Authorization`, `Cookie`, `X-Api-Key`, or the Firecrawl API key) are **never** sent over TLS 1.2. The Firecrawl cloud request always uses TLS 1.3, even when `--tls12` is on.
- TLS 1.2 obeys the same address policy as TLS 1.3 over IPv4 and IPv6 (including `[::1]`): LAN addresses are reachable from the command line unless `--public-only`, `serve` still needs `--allow-private`, and link-local/metadata addresses are always refused.
- TLS 1.2 connections are kept alive and reused per origin in a small pool (up to 8 idle per origin, 16 in total), including across `serve` workers; each reuse takes the current request's deadline, and a connection the server closed or that timed out is discarded and a fresh one dialed. The trust store is loaded once and cached; on macOS without `FCB_KEYCHAIN`, a TLS 1.2 handshake refused with an unknown issuer is retried against the Keychain roots only after that failure. Redirects are followed hop by hop, so a fallback keeps the rewritten request: 301/302/303 turn POST into GET and drop body and `Content-*` headers; 307/308 preserve them.
- The implementation is hand-written on Blood primitives and pre-alpha. `python3 tests/tls12_integration.py ./fcb` runs against a local `openssl s_server`; `python3 tests/tls12_hostile.py ./fcb` runs against a server written to misbehave (loopback only).

## Limits

- **TLS 1.3, with opt-in TLS 1.2 fallback.** Without `--tls12`, TLS 1.2-only sites fail locally. Cloud fallback may help for `scrape` and `serve`.
- **Strict HTTP/1.1 parser.** Some servers' replies are rejected as malformed (`bad reply at byte N`). No HTTP/2 client.
- **No JavaScript rendering, PDFs or Office files locally.** A JavaScript-heavy page may return incomplete Markdown without triggering a retry.
- **Charsets come from what the page declares:** a byte-order mark, the `Content-Type` header, or a `<meta>` tag near the top, as in browsers. A page that declares nothing is read as UTF-8, with no guessing. `fcb file` reads UTF-8 only.
- **The HTML-to-markdown converter is a streaming tag scanner, not a WHATWG tree builder.** That is a large part of why it is fast. It keeps a little more boilerplate than Local on some sites, decodes only the most common named entities, so a letter written as `&eacute;` comes through as written, and slows down on absurd nesting (20,000 nested lists took 0.9 s).
- **Pre-alpha everything.** Blood changes weekly, has no package registry, and its TLS has had no audit.

## Build from source

You need Clang 16 or newer (Xcode's command line tools on macOS). From the repository root, download and review the [Blood installer](https://github.com/anomalyco/blood/blob/41b020de0f8213cccfbd1d538d937ca0eb4b9c1a/tools/install/install.sh) before running it.

```sh
curl -fsSLO https://raw.githubusercontent.com/anomalyco/blood/41b020de0f8213cccfbd1d538d937ca0eb4b9c1a/tools/install/install.sh
```

```sh
sh install.sh --version 0.0.24          # about 240 MB in ~/.blood
export PATH="$HOME/.blood/bin:$PATH"

blood pkg fetch     # the http package, pinned to v0.0.24 in package.lock
blood test          # ok ... passed=70 failed=0
blood build         # writes ./fcb (optimized; about 6 s on an M5 Max, 22 s on a 4-core VM)
```

On a pre-Haswell x86-64 CPU, build with `BLOOD_CPU=generic blood build`.

### Windows

Blood calls its own Windows support experimental. Install it with [its Windows notes](https://github.com/anomalyco/blood/blob/41b020de0f8213cccfbd1d538d937ca0eb4b9c1a/docs/windows-bootstrap.md#install-it), which also list the LLVM and Visual Studio parts it needs. Then, from the repository root:

```powershell
blood pkg fetch
blood test
blood build -o fcb.exe
blood build --target aarch64-pc-windows-msvc -o fcb-arm64.exe   # for ARM64, from the x64 compiler
```

[CI](.github/workflows/test.yml) builds fcb on Windows x64 and ARM64, then scrapes a page over HTTPS and runs the crawl and serve tests with the result. [@WissiW](https://github.com/WissiW) and [@arditiyanto-rgb](https://github.com/arditiyanto-rgb) got it working on their own machines first ([#4](https://github.com/kllymx/firecrawl-blood/issues/4)).

## Layout

| File | What it does |
|---|---|
| `main.blood` | CLI, JSON envelopes, `crawl --out` files |
| `fetch.blood` | Request headers, redirects, gzip, certificate roots, the metadata-address guard, `Web13` |
| `roots_extra.blood` | `--ca-file` / `FCB_CA_FILE`, added to the system roots |
| `tls12.blood`, `tls12_conn.blood`, `fetch12.blood` | TLS 1.2 client, record stream, HTTP/1.1 over it with a keep-alive pool and the opt-in fallback layer |
| `charset.blood` | Text from bytes in any charset a page declares |
| `scrape.blood` | One page: fetch, block detection, Cloud fallback |
| `cloud.blood` | Firecrawl Cloud fallback |
| `html.blood` | HTML to markdown, main-content rules, metadata |
| `crawl.blood` | robots.txt, sitemaps, `map`, the crawl worker pool |
| `serve.blood` | `/v2/scrape` server |
| `tests/*_hostile.py` | sites, addresses and callers that misbehave, on loopback: `python3 tests/crawl_hostile.py ./fcb` |
| `tests/tls12_integration.py` | TLS 1.2 against `openssl s_server`, with a damaging proxy and loopback servers |
| `tests/tls12_hostile.py` | TLS 1.2 against a server written to misbehave, plus pooling, API-key and chunked-body cases |
| `roots.blood` | Mozilla's CA certificates, generated by `tools/mkroots.py` |
| `suffixes.blood` | the Public Suffix List and its lookup, generated by `tools/mksuffixes.py` |
| `charset_tables.blood` | The WHATWG charset tables, generated by `tools/mkcharsets.py` |
| `*_tests.blood` | unit tests |
