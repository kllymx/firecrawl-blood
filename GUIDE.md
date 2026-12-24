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

Flags follow Local's: `--limit` (crawl 100, map 5000), `--max-depth`, `--entire-domain`, `--concurrency` (8, max 64), `--out`, `--ignore-robots`, `--timeout MS`, `--public-only`. Beyond Local, see [Polite crawling](#polite-crawling).

`crawl` runs `--concurrency` workers. Each one fetches a page, converts it and queues its links. Without `--out`, pages come back in queue order. `--out` writes `0001-docs.firecrawl.dev_page.md` files with `url` and `title` front matter, named as Local does but numbered as they finish. Without `--out` it prints one JSON document with every page.

`serve` runs up to 32 scrapes at once and answers the Firecrawl SDKs. With the Python SDK:

```python
from firecrawl import Firecrawl
fc = Firecrawl(api_key="fc-local", api_url="http://127.0.0.1:3002")
print(fc.scrape("https://example.com/").markdown[:200])
```

## Firecrawl Cloud fallback

By default, `scrape`, `serve` and `search --scrape` can retry a page through Firecrawl Cloud after a connection failure, a bot check, or a response that fcb can't parse locally, such as an Office file or a PDF that `pdftotext` could not read (it is missing, the file is damaged, encrypted or only has scanned pages, or a limit was hit). Cloud results carry `"source": "firecrawl-cloud"`. `crawl` and `map` don't use that fallback.

| Variable | Effect |
|---|---|
| `FIRECRAWL_CLOUD=off` | Never call the cloud. Unset means on, as in Local. |
| `FIRECRAWL_API_KEY` | A cloud retry can use your account's credits. Without a key, the request is subject to keyless access limits. |
| `FIRECRAWL_API_URL` | Cloud endpoint (default `https://api.firecrawl.dev`). Use only an HTTPS endpoint you trust. |

The cloud request includes the full URL (including query parameters), Markdown format, `onlyMainContent`, the fcb origin and version, and your API key as a bearer token if set. Don't use signed links, credentials or private data. Set `FIRECRAWL_CLOUD=off` before starting the CLI or server to keep requests local to your machine and the target site.

## Safety

- Cloud metadata and link-local addresses (169.254.0.0/16, 100.100.100.200, fe80::/10, and their IPv4-mapped forms) are always refused, after DNS resolution.
- `serve` listens on 127.0.0.1 only and has no client authentication. Don't expose it to the network. It refuses localhost and private network targets unless you pass `--allow-private`, and requests that come from a web page: an `Origin` or `Host` that is not this machine gets a 403.
- On the command line, `scrape`, `crawl`, `map` and `search --scrape` can reach your LAN, as Local's do. `--public-only` turns that off.
- Sitemaps are read only from the site being crawled, whoever names them: robots.txt, a redirect or a sitemap index.
- **Certificates on macOS** are checked against Mozilla's CA list, compiled in as of Dec 3, 2026 (`roots.blood`). This skips the system Keychain, which is slow to read. If a site's CA is not on that list, fcb tries again with the Keychain. Two things follow: a CA you marked as distrusted in the Keychain is still trusted if Mozilla lists it, and the list only changes when fcb is rebuilt. `FCB_KEYCHAIN=1` uses only the Keychain. The fallback has a unit test with a stand-in, not a test against a real Keychain-only CA. Without `FCB_KEYCHAIN=1`, a server that speaks only TLS 1.2 is checked against the list and `--ca-file`, not against the Keychain; that variable does not go together with `--ca-file`.

## Limits

- **TLS 1.3 first, TLS 1.2 as a fallback** (see [TLS 1.2](#tls-12-and-extra-certificate-authorities)). Only ECDHE suites with AES-GCM or ChaCha20-Poly1305; servers that offer only CBC, RC4 or static-RSA suites still fail.
- **Strict HTTP/1.1 parser.** Some servers' replies are rejected as malformed (`bad reply at byte N`). No HTTP/2 client.
- **IPv4 only.**
- **PDFs are read by poppler's `pdftotext -layout`, not by fcb.** Office files are still not read locally.
- **JavaScript runs only with `--js`** (see [JavaScript](#javascript)). Without it, a JavaScript-heavy page may return incomplete Markdown without triggering a retry.
- **The HTML-to-markdown converter is a streaming tag scanner, not a WHATWG tree builder.** That is a large part of why it is fast. It keeps a little more boilerplate than Local on some sites, leaves a few rarer named entities (`&zcaron;`, `&dstrok;`) undecoded, and slows down on absurd nesting (20,000 nested lists took 1.3 s).
- **Pre-alpha everything.** Blood changes weekly, has no package registry, and its TLS has had no audit.
- `blood lint` reports swallowed-error warnings (best-effort fallbacks that drop an error on purpose).

## Build from source

You need Clang 16 or newer (Xcode's command line tools on macOS). From the repository root, download and review the [Blood installer](https://github.com/anomalyco/blood/blob/aca318dd3399d2e5fd63f1c4ac201eb34419c615/tools/install/install.sh) before running it.

```sh
curl -fsSLO https://raw.githubusercontent.com/anomalyco/blood/aca318dd3399d2e5fd63f1c4ac201eb34419c615/tools/install/install.sh
```

```sh
sh install.sh --version 0.0.20          # about 230 MB in ~/.blood
export PATH="$HOME/.blood/bin:$PATH"

blood pkg fetch     # the http package, pinned to v0.0.20 in package.lock
blood test          # needs pdftotext (poppler-utils); ok ... passed=57 failed=0
blood build         # writes ./fcb (optimized; about 4 s on an M5 Max, 36 s on a 4-core VM)
```

On a pre-Haswell x86-64 CPU, build with `BLOOD_CPU=generic blood build`.

## Search (SearXNG)

```sh
export FCB_SEARXNG_URL=http://127.0.0.1:8080            # or --searxng URL
./fcb search "café con leche" --limit 5 --site example.org --lang es
./fcb search "open data" --json --scrape            # Firecrawl's data.web[] list, each result fetched
curl -s localhost:3002/v2/search -d '{"query":"open data","limit":5,"scrapeOptions":{"formats":["markdown"]}}'
```

Works with any SearXNG that has the JSON format enabled. Results are always filtered by `--site` here too, because not
every source honours `site:`; descriptions are cut to about 300 characters unless `--full-text` (`"fullText": true` in the API). The query is percent-encoded as UTF-8 (accents, ñ, quotes and `&` are safe).
Engines that fail (a CAPTCHA, a suspended engine) are listed as warnings next to the results; if some
fail and SearXNG has no results at all, or it is down or answers something that is not JSON, it is an error with the reason (exit 1; HTTP 502 from
`serve`). In `serve`, searches are spaced by `FCB_SEARCH_DELAY_MS` (2000), so a burst does not get the
engines blocked, and once ten are waiting the next gets a 429; `fcb search` runs one search, so a loop in the shell has to pause by itself. One search is one request to SearXNG
(no paging): 5 results unless `--limit` says otherwise, at most 50, or 20 in `serve`.

The API reads `query`, `limit`, `lang`, `site`, `fullText` and `scrapeOptions.onlyMainContent`; other Firecrawl fields
(`includeDomains`, `sources`, `tbs`, `location`) are ignored. There is no `/v1/search`, whose answer has another shape.
`--scrape` (and `scrapeOptions` in the API) scrapes each result with the normal scrape and its limits, and **obeys robots.txt**:
a disallowed page is not fetched and is marked `"scrape":{"skipped":"robots.txt"}` (`--ignore-robots` turns that off on the command line); pages of one host are spaced by `--delay`
(500 ms in `serve`) or the site's `Crawl-delay`.
**Network policy:** the SearXNG address comes only from the configuration (`--searxng` / `FCB_SEARXNG_URL`), never from a request,
and is the only private address `serve` will talk to. The URLs in the results are fetched under the usual policy: `serve` still
refuses private targets unless started with `--allow-private`. A SearXNG over `https://` goes through the normal client and so
needs a public address, or `--allow-private`. It must have an IPv4 address and no user or password. Scraping the results of one search
takes up no new page after 180 s; those left say so. Tests: `python3 tests/search_fake.py ./fcb` (a fake SearXNG).

A result can also go through the [cloud fallback](#firecrawl-cloud-fallback), like any page of `scrape`: it then says
`"source": "firecrawl-cloud"`. A page that looks like a bot check or a refusal has a `"scrape":{"warning":...}`.

## Polite crawling

`--delay MS` leaves that long between the starts of two requests of a crawl (robots.txt aside) and `--per-domain N` caps the connections open to the
site; both are off by default (`--delay 500 --per-domain 2` is a gentle pace). A `Crawl-delay` in robots.txt raises the pause (up to 30 s) and says so; sitemaps are paced like pages (in `crawl`; `map` does not pause). A 429 or 503 with `Retry-After` of up to 60 s
stops the whole crawl for that long, and the page is asked for once more. `robots.txt` is obeyed unless `--ignore-robots`, in `map` too. Several pages given to `scrape` are
spaced by `--delay` when they share a host.

- `--include PATTERN` / `--exclude PATTERN` (repeatable, also in `map`): `*` matches any run of characters, case is ignored,
  the pattern is matched on the path with its query (`/guide/*`, `*.pdf`, `*lang=en`), or on the whole URL when it starts with
  `http`. An exclude always wins; with includes, a URL must match one. They filter what is queued, never the start page
  or where it redirects; robots.txt covers that one too. A final slash makes no difference: `/guide/*` is for `/guide` as well.
- Sitemaps are read (plain, index and `.xml.gz`, `Sitemap:` lines from robots.txt and `/sitemap.xml`) and seed the crawl, up to 50 files and
  50,000 addresses, until there are four wanted ones for each page of `--limit`;
  `--no-sitemap` turns that off.
- `--out DIR` writes each page as it finishes (`0001-host_path.md`, numbered in completion order) with a journal,
  `DIR/.fcb-crawl.jsonl`. After an interruption (even `kill -9`) `--resume` continues: finished pages are not fetched again, the
  queue and the robots-skipped list come back from the journal, numbering carries on. Pages that failed are not retried, except those
  that could not be written. One crawl at a time may use a directory.
  Without `--resume`, a directory that already holds a journal is refused; a journal of another start URL, depth, filters
  or page options is refused too; `--limit` may change, and up to 20,000 sitemap addresses are kept for that (so a crawl with `--out` may read more sitemaps than its limit needs).
  What sitemaps and robots.txt said in the first run holds, even with `--no-sitemap` or `--ignore-robots` later. A crawl that cannot write its pages or its journal stops with an error.
- Checks: `python3 tests/crawl_polite.py ./fcb` runs against a local site that logs every request.

## JavaScript

```sh
./fcb scrape https://quotes.toscrape.com/js/ --js --markdown
./fcb crawl https://example.com --js --wait-for 1000 --out pages
./fcb serve --js        # then {"url": ..., "js": true} or {"url": ..., "waitFor": 1000}
```

Off unless you ask. `--js` loads each page in a local Chromium (Chrome will do) and converts the document as it stands once the
page has loaded and gone quiet; `--wait-for MS` waits that much longer, and turns `--js` on by itself. `--browser PATH` or `FCB_CHROMIUM` names the browser, else
the usual places are tried; fcb does not download one. It takes about a second per page.

**Chromium gets no network.** It stops at every request, and fcb makes it with its own client (TLS, `--ca-file`, limits and
all) and hands the answer back. So the network rules are the ones above, checked on the address that is dialled, with no second
resolver to disagree with. On top of that, a page can only ask for public addresses, on the command line too; the exception is a
start URL that itself names a private address or `localhost`, and then only for that origin and until the page leaves it: links, redirects and search results never open another. WebSocket, WebRTC, WebTransport,
service workers, event streams, other frames, pictures, fonts and media do not load, and text inside a shadow DOM is left out; stylesheets come back empty. Scripts may GET, HEAD, POST and
OPTIONS, no other method. A page that keeps reloading itself is read as it stands after ten documents.

**The sandbox stays on.** fcb never passes `--no-sandbox`. Ubuntu 23.10 and newer keep it from working for browsers without an
AppArmor profile, and fcb then says so. Distribution packages of Chrome bring one; for another build, save this as
`/etc/apparmor.d/fcb-chromium` with the right path and load it with `sudo apparmor_parser -r /etc/apparmor.d/fcb-chromium`:

```
abi <abi/4.0>,
include <tunables/global>
profile fcb-chromium /path/to/chrome flags=(unconfined) {
  userns,
}
```

A systemd *user* service with `PrivateTmp`, `ProtectHome` or `ProtectSystem` cannot run it on those systems either: they put the
service in a namespace where AppArmor denies the sandbox.

Each page gets its own browser and an empty profile in a 0700 directory, removed afterwards, also when fcb is killed. Limits:
`--timeout` plus `--wait-for` (60 s at most), 400 requests and 64 MiB per page (8 MiB
each for what scripts ask for), 1.5 GiB of private memory (Linux;
`FCB_JS_MAX_MEMORY_MB` lowers it), two browsers at once; `serve` turns renders away
when eight more are waiting. In `crawl` and `search`, a script that moves the page before it has loaded counts as a
redirect; after that the page is kept as it is. In `crawl`, robots.txt and `--delay` govern the pages, not what
their scripts ask for. `python3 tests/js_render.py ./fcb` runs on loopback.

## PDFs

`scrape`, `crawl` and `serve` turn a PDF (by content type or `%PDF-` magic) into text with `pdftotext -layout`
(poppler-utils; `FCB_PDFTOTEXT=/path` picks the program). Pages are separated by a blank line, `---` and a blank line.
Why not pure Blood: the PDFs that matter are tables laid out as separate text runs; `-layout` rebuilds rows and columns. How it runs: the PDF goes in and the text comes out
through pipes, so nothing touches the disk; environment reduced to PATH/LANG/HOME; at most four at once (the next waits up to 60 s for its turn); limits of 120 s,
64 MiB of text, 120 s of CPU and 2 GiB of memory (not on macOS). `FCB_PDF_TIMEOUT` and `FCB_PDF_MAX_TEXT` can only lower theirs. It is killed when fcb is.
`crawl` follows PDF links unless `--no-pdf`, or when there is no `pdftotext`.
poppler parses untrusted files: keep it updated.
`sh tests/pdf_limits.sh ./fcb` checks the limits with stand-in programs.

## TLS 1.2 and extra certificate authorities

fcb tries TLS 1.3. If the server answers with `handshake_failure`, `protocol_version` or closes the connection on
the hello (a reset does not count), the request is repeated on a new connection over TLS 1.2 (`tls12.blood`, `tls12_conn.blood`,
`fetch12.blood`). Hosts that needed it are remembered for the run. Certificate errors never trigger it.

- Suites: ECDHE-{RSA,ECDSA} with AES-128-GCM, AES-256-GCM, ChaCha20-Poly1305; groups X25519, P-256, P-384.
- Required: extended_master_secret and secure renegotiation (RFC 7627, RFC 5746). `--tls12-no-ems DOMAIN` (repeatable,
  or `FCB_TLS12_NO_EMS=a.org,b.org`) accepts servers of that domain without extended_master_secret; the error names the host
  when it is needed. fcb does no resumption, no renegotiation and no client certificates, which are what the attacks on the
  plain master secret need.
- Certificate chain, expiry, host name and the ServerKeyExchange signature are checked as for TLS 1.3
  (`pkg/tls`). A `ServerHello.random` carrying the TLS 1.3 downgrade sentinel aborts, and the second
  hello says it is a fallback (RFC 7507).
- Pre-alpha, hand-written on top of Blood's primitives and **not audited**. `python3 tests/tls12_integration.py ./fcb`
  runs against a local `openssl s_server`;
  `python3 tests/tls12_hostile.py ./fcb` runs against a server written to misbehave.

`--ca-file FILE` (repeatable) or `FCB_CA_FILE=a.pem:b.pem` adds certificate authorities to the trusted ones. Use
it for servers that send an incomplete chain (a missing intermediate). The file may hold intermediates. Every certificate in it
is trusted for every host, whatever happens to the one that signed it: keep the file short. A missing, empty
or non-PEM file stops the run.

## Layout

| File | What it does |
|---|---|
| `main.blood` | CLI, JSON envelopes, `crawl --out` files |
| `fetch.blood` | Request headers, redirects, gzip, certificate roots, the metadata-address guard |
| `scrape.blood` | One page: fetch, block detection, Cloud fallback |
| `cloud.blood` | Firecrawl Cloud fallback |
| `html.blood` | HTML to markdown, main-content rules, metadata |
| `crawl.blood` | robots.txt, sitemaps, `map`, the crawl worker pool |
| `serve.blood` | `/v2/scrape` and `/v2/search` server |
| `browser.blood` | `--js`: Chromium over a DevTools pipe, with fcb as its only way out |
| `roots.blood` | Mozilla's CA certificates, generated by `tools/mkroots.py` |
| `tls12.blood`, `tls12_conn.blood`, `fetch12.blood` | TLS 1.2 client and the HTTP request over it |
| `roots_extra.blood` | `--ca-file` |
| `pdf.blood` | PDF to text through `pdftotext` |
| `search.blood` | SearXNG search, `search_tests.blood`, `tests/search_fake.py` |
| `tests/*_hostile.py` | servers, sites, journals and callers that misbehave |
| `tests/crawl_polite.py` | pace, connections, robots, filters, sitemaps and resume against a logging local site |
| `tests/tls12_integration.py` | TLS 1.2 against `openssl s_server`, with a damaging proxy |
| `*_tests.blood` | unit tests |
