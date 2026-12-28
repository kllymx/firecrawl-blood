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

### Politeness

`crawl` is polite by default: `--delay MS` is the pause between request starts (500 ms) and `--per-domain N` the most connections open at once (2). A `Crawl-delay` in robots.txt only raises the pause (up to 30 seconds, decimal values allowed); it never lowers it. The pause covers sitemaps too, so a slow site's `sitemap.xml` and its sitemaps are not fetched back to back.

A `429` or `503` reply is retried once per page after `Retry-After`, given in seconds or as an HTTP `IMF-fixdate`. Two limits apply: at most 60 seconds are waited for a single reply, and `--retry-budget MS` caps the total wait for the whole crawl (30000 ms by default). A `Retry-After` beyond either limit is not waited for and the page is reported as an error. The wait holds the whole crawl back, not just the worker that saw it.

### Filters, sitemaps and map

`crawl` and `map` take `--include-glob PATTERN` and `--exclude-glob PATTERN` (both repeatable). These are globs, not Firecrawl Local's `--include`/`--exclude` regular expressions: `*` matches any run of characters (including `/` and `?`), everything else is literal, case does not matter, and the whole pattern must match. A pattern is matched against the path with its query (`/guide/*`, `*.pdf`, `*?lang=en`), or against the whole URL when it starts with `http` in any case. Excludes always win; when there are includes one of them must match. The start page of a `crawl` is fetched even when it does not match. `map` applies the same filters to its list.

`--no-sitemap` skips sitemap.xml and the sitemaps named in robots.txt. Sitemaps may be plain XML or `.xml.gz` (gzip-compressed, including sitemap indexes). A sitemap on another site, such as a CDN, must be HTTPS and is never fetched from a private address. A sitemap or link on another port of the same host is out of scope. Only URLs that pass the crawl's scope and filters count against the sitemap limits, so a huge sitemap of unwanted URLs cannot crowd out the wanted ones.

`map` lists URLs regardless of `robots.txt` by default, as 0.3.x did, and fetches the start page even when `robots.txt` disallows it; `--respect-robots` applies `robots.txt` to the start page, the destinations of redirects and the list. A redirect is followed only within the same site domain and port. `map --ignore-robots --no-sitemap` does not request `robots.txt` at all. Filtering and crawling both treat the host and its non-default port as part of the site: a link or sitemap on another port of the same host does not enter.

A `robots.txt` 4xx response allows everything. A 429, a 5xx response, a network failure or a robots.txt that redirects to another host or port is treated as "do not crawl this site" rather than allowing everything; `crawl` and `map` then ask for no sitemaps, and `map` lists nothing. A sitemap 429/503 with `Retry-After` (seconds or HTTP date) is waited out once within the crawl's retry budget; otherwise that sitemap is skipped.

### Output and resume

`crawl` runs `--concurrency` workers (at most `--per-domain`). Each one fetches a page, converts it and queues its links, and pages come back in queue order. Without `--out` it prints one JSON document with every page.

With `--out DIR`, each page is written atomically as it finishes as `0001-docs.firecrawl.dev_page.md`, with `url` and `title` front matter, the same names Local uses; the number follows a deterministic breadth-first order (depth, then canonical URL), so running the same command again gives the same names even with concurrent workers. A journal, `.fcb-crawl.jsonl`, is kept beside the pages. Pages that fail are reported as errors, make the command exit `1` (the error detail goes to stderr), and are not marked done in the journal.

`--resume` continues an interrupted crawl in the same directory, including one killed with `kill -9`: finished pages are not fetched again, failed pages are retried (and their links followed once they succeed), and new page numbers carry on after the old ones. Without `--resume`, running the same command in the same directory starts the crawl over, overwriting the journal and pages as before. Only one crawl may use a directory at a time: a second one is refused while the first holds the lock. The journal is checked against the start URL and every option that changes the result (`--max-depth`, `--entire-domain`, `--ignore-robots`, `--no-sitemap`, `--full-page`, `--include-glob`/`--exclude-glob`); a different crawl is refused. Addresses and file names in the journal are validated again on resume, so an edited journal cannot fetch outside the crawl's scope or name a file outside the output directory. An invalid start URL fails before creating the directory or journal.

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

## Limits

- **TLS 1.3 only.** TLS 1.2-only sites fail locally. Cloud fallback may help for `scrape` and `serve`.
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
blood test          # ok ... passed=43 failed=0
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
| `tests/*_hostile.py` | sites, addresses and callers that misbehave, on loopback: `python3 tests/crawl_hostile.py ./fcb` |
| `roots.blood` | Mozilla's CA certificates, generated by `tools/mkroots.py` |
| `suffixes.blood` | the Public Suffix List and its lookup, generated by `tools/mksuffixes.py` |
| `charset_tables.blood` | The WHATWG charset tables, generated by `tools/mkcharsets.py` |
| `*_tests.blood` | unit tests |
