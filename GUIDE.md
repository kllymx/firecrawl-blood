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

Flags follow Local's: `--limit` (crawl 100, map 5000), `--max-depth`, `--entire-domain`, `--concurrency` (8, max 64), `--out`, `--ignore-robots`, `--timeout MS`, `--public-only`.

`crawl` runs `--concurrency` workers. Each one fetches a page, converts it and queues its links, and pages come back in queue order. `--out` writes `0001-docs.firecrawl.dev_page.md` files with `url` and `title` front matter, the same names Local uses. Without `--out` it prints one JSON document with every page, plus `errors`, `robotsBlocked` and `warnings` arrays.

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
- **Certificates on macOS** are checked against Mozilla's CA list, compiled in as of Dec 3, 2026 (`roots.blood`). This skips the system Keychain, which is slow to read. If a site's CA is not on that list, fcb tries again with the Keychain. Two things follow: a CA you marked as distrusted in the Keychain is still trusted if Mozilla lists it, and the list only changes when fcb is rebuilt. `FCB_KEYCHAIN=1` uses only the Keychain. The fallback has a unit test with a stand-in, not a test against a real Keychain-only CA.

## JavaScript

```sh
./fcb scrape https://quotes.toscrape.com/js/ --js --markdown
./fcb crawl https://example.com --js --wait-for 1000 --out pages
./fcb serve --js        # then {"url": ..., "js": true} or {"url": ..., "waitFor": 1000}
```

Off unless you ask. `--js` loads each page in a local Chromium (Chrome will do) and converts the document as it stands once the page has loaded and gone quiet; `--wait-for MS` waits that much longer after load, and turns `--js` on by itself. `--browser PATH` or `FCB_CHROMIUM` names the browser, else the usual places are tried; fcb does not download one.

**Chromium gets no network.** It stops at every request, and fcb makes it with its own client (TLS, `--ca-file` when present, limits and all) and hands the answer back. So the network rules are the ones above, checked on the address that is dialled, with no second resolver to disagree with. A page can only ask for public addresses, on the command line too; the exception is a start URL that itself names a private address or `localhost`, and then only for that origin and only for as long as the page stays on it: once a navigation to another origin succeeds the old origin is closed for good, and a move that fails or is called off gives the old page its own origin back. Links, redirects and other pages never open another private address. WebSocket, WebRTC, WebTransport, service workers, event streams, other frames, pictures, fonts and media do not load; text inside a shadow DOM is left out. Stylesheets are answered locally as empty CSS and do not count against the page's 400-request limit. Scripts may GET, HEAD, POST and OPTIONS; PUT, PATCH and DELETE are refused. `fetch` and form bodies (sent as `postDataEntries`) are forwarded. A page that keeps reloading itself is read as it stands after ten documents.

**When a page is read.** After load (and `--wait-for`) fcb waits until no request has been in flight for 1.5 s, measured from the last network activity; chained fetches and timers shortly after load are given time, up to 9 s past load (and `--wait-for`) for a request still under way or a page that never rests. `--timeout` plus `--wait-for` (60 s at most) remains the overall ceiling. In `crawl`, a script that moves the page before it has loaded counts as a redirect; after load, a move to another normal page is followed as a `302` redirect so `crawl --js` visits it, while a move to a download, `204`, `205` or a failed navigation keeps the loaded page as it was (if the page used `history.pushState`, links and metadata use its final URL). In `crawl`, robots.txt and the crawler's page rules govern pages, not what their scripts ask for.

**Limits and warnings.** Each page gets its own browser and an empty profile in a 0700 directory, removed afterwards, also when fcb is killed. Per page: 400 requests that are really made (refused pictures, media, fonts, pings, prefetch, manifests, event streams, other frames and non-http(s) URLs do not use the quota; locally answered stylesheets do not either), 64 MiB of answer bytes, and 32 MiB per script or other subresource (larger ones are left out), 1.5 GiB of private memory on Linux (`FCB_JS_MAX_MEMORY_MB` lowers it; the memory limit is not measured on macOS), and two browsers at once; `serve` turns renders away when ten are running or waiting. When a resource is left out for size, the page's request/byte limit, a timeout or a page that was still active when its time to settle ran out, fcb prints a `warning:` line on stderr and puts a `warnings` array in the JSON output (`data.warnings` in `scrape`/`serve`, in the error envelope, and at the top level of `crawl`, including warnings from redirected or failed pages); this is separate from `blocked`, which is only for a bot check or refusal. Renders that are admitted wait for a browser slot for as long as it takes; only `serve` admission (ten renders running or waiting) turns new ones away. `python3 tests/js_render.py ./fcb [--browser PATH]` runs on loopback.

**The sandbox stays on.** fcb never passes `--no-sandbox`. Ubuntu 23.10 and newer keep it from working for browsers without an AppArmor profile, and fcb then says so. Distribution packages of Chrome bring one; for another build, save this as `/etc/apparmor.d/fcb-chromium` with the right path and load it with `sudo apparmor_parser -r /etc/apparmor.d/fcb-chromium`:

```
abi <abi/4.0>,
include <tunables/global>
profile fcb-chromium /path/to/chrome flags=(unconfined) {
  userns,
}
```

A systemd *user* service with `PrivateTmp`, `ProtectHome` or `ProtectSystem` cannot run it on those systems either: they put the service in a namespace where AppArmor denies the sandbox.

## Limits

- **TLS 1.3 only.** TLS 1.2-only sites fail locally. Cloud fallback may help for `scrape` and `serve`.
- **Strict HTTP/1.1 parser.** Some servers' replies are rejected as malformed (`bad reply at byte N`). No HTTP/2 client.
- **JavaScript runs only with `--js`** (see [JavaScript](#javascript)). Without it, a JavaScript-heavy page may return incomplete Markdown without triggering a retry. PDFs and Office files are still not read locally.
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
blood test          # ok ... passed=52 failed=0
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
| `fetch.blood` | Request headers, redirects, gzip, certificate roots, the metadata-address guard |
| `charset.blood` | Text from bytes in any charset a page declares |
| `scrape.blood` | One page: fetch, block detection, Cloud fallback |
| `cloud.blood` | Firecrawl Cloud fallback |
| `html.blood` | HTML to markdown, main-content rules, metadata |
| `crawl.blood` | robots.txt, sitemaps, `map`, the crawl worker pool |
| `serve.blood` | `/v2/scrape` server |
| `browser.blood` | `--js`: Chromium over a DevTools pipe, with fcb as its only way out |
| `tests/*_hostile.py` | sites, addresses and callers that misbehave, on loopback: `python3 tests/crawl_hostile.py ./fcb` |
| `tests/js_render.py` | `--js` against loopback pages (`--browser PATH` to name Chromium) |
| `roots.blood` | Mozilla's CA certificates, generated by `tools/mkroots.py` |
| `suffixes.blood` | the Public Suffix List and its lookup, generated by `tools/mksuffixes.py` |
| `charset_tables.blood` | The WHATWG charset tables, generated by `tools/mkcharsets.py` |
| `*_tests.blood` | unit tests |
