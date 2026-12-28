# fcb guide

[Overview and downloads](README.md) · [Commands](#use) · [Cloud fallback](#firecrawl-cloud-fallback) · [Safety](#safety) · [PDFs](#pdfs) · [Limits](#limits) · [Source build](#build-from-source)

## Use

Start with public URLs. The examples disable cloud retries for this terminal session.

```sh
export FIRECRAWL_CLOUD=off
./fcb scrape https://example.com                 # Firecrawl JSON: {"success":true,"data":{"markdown":...,"metadata":{...}}}
./fcb scrape https://example.com --markdown      # just the markdown
./fcb scrape https://example.com https://example.org   # several pages: a JSON array of envelopes
./fcb scrape https://example.com --full-page     # keep nav, header, footer and asides
./fcb scrape https://example.com/report.pdf --pdf --markdown  # PDFs need --pdf

./fcb crawl https://docs.firecrawl.dev/ --limit 100 --out docs   # one markdown file per page, an index on stdout
./fcb crawl https://example.com --max-depth 2 --entire-domain --concurrency 32
./fcb crawl https://example.com --pdf --limit 10 # follow PDF links too
./fcb map https://docs.firecrawl.dev/ --search scrape --limit 50  # {"success":true,"links":[...]}

./fcb serve --port 3002                          # POST /v2/scrape (and /v1/scrape) on 127.0.0.1
./fcb serve --port 3002 --pdf                    # also convert PDFs locally in the server
```

Flags follow Local's: `--limit` (crawl 100, map 5000), `--max-depth`, `--entire-domain`, `--concurrency` (8, max 64), `--out`, `--ignore-robots`, `--timeout MS` (whole page budget, 30 s by default and must be greater than 0, also for crawl and serve), `--public-only`, `--pdf` (opt-in; see [PDFs](#pdfs)).

`crawl` runs `--concurrency` workers. Each one fetches a page, converts it and queues its links, and pages come back in queue order. `--out` writes `0001-docs.firecrawl.dev_page.md` files with `url` and `title` front matter, the same names Local uses. Without `--out` it prints one JSON document with every page.

`map` lists subdomains too. The [Public Suffix List](https://publicsuffix.org/) decides where a site ends, as in Local: `docs.example.co.uk` belongs to `example.co.uk`, but `someone.github.io` and `another.github.io` are separate sites.

`serve` runs up to 32 scrapes at once and answers the Firecrawl SDKs. Each request has a `--timeout` budget (30 s by default). PDF conversions are capped at four at a time; a fifth PDF gets an immediate error instead of holding a worker. With the Python SDK:

```python
from firecrawl import Firecrawl
fc = Firecrawl(api_key="fc-local", api_url="http://127.0.0.1:3002")
print(fc.scrape("https://example.com/").markdown[:200])
```

## Firecrawl Cloud fallback

By default, `scrape` and `serve` can retry a page through Firecrawl Cloud after a connection failure, a bot check, or a response that fcb can't parse locally, such as an Office file or a PDF when `--pdf` is off (or `pdftotext` could not read it). Cloud results carry `"source": "firecrawl-cloud"`. `crawl` and `map` don't use that fallback.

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

## PDFs

PDFs are opt-in: pass `--pdf` to `scrape`, `crawl` or `serve` (there is no `--no-pdf`; it is an unknown flag). Without `--pdf`, PDFs keep the 0.3.1 behaviour: they are not read locally and may be handed to Firecrawl Cloud.

With `--pdf`, a PDF (by `application/pdf`/`application/x-pdf` or by `%PDF-` at the start when the Content-Type is empty or generic, such as `application/octet-stream`) becomes text through poppler's `pdftotext -layout`. An explicit non-PDF type such as `text/html` is never overridden by the magic bytes. The body is gunzipped before sniffing and conversion, and pages are separated by a blank line, `---` and a blank line. Titles come from the file name; only known extensions (`.pdf`, `.html`, `.htm`, `.txt`, `.md`, in any case) are removed, so `1810.04805` and `1810.04805v2` keep their names.

`pdftotext` is found in the usual places or with `FCB_PDFTOTEXT=/path`; `FCB_PDF_TIMEOUT` (seconds) and `FCB_PDF_MAX_TEXT` (bytes) can only lower the 120 s and 64 MiB defaults. The process gets the PDF and returns text through pipes, with no temporary files: arguments are a vector (no shell), the environment is only `PATH`/`LANG`/`HOME`, its own process group, 120 s CPU, 2 GiB of address space where the system can limit it (not macOS), and it is killed when fcb dies, however it dies. At most four PDF conversions run at once.

`--timeout MS` (30 s by default; `0` is refused) is the whole budget for a page in `scrape`, `crawl` and `serve`: HTTP, decompression, PDF conversion and the cloud retry share the remaining time. At most four PDF conversions run at once. In `crawl`, a worker waits for a free slot within the page's remaining budget, so eight workers with more than four PDFs still read every PDF. In `serve`, a PDF that finds all four conversion slots busy fails at once (`too many PDFs are being read; try again`) instead of occupying a worker. A capacity rejection or a local time-out in the PDF step is a local error: it does not set `blocked: true` and does not try Firecrawl Cloud. A PDF that `pdftotext` cannot read or that has no text (a scan) still gets the cloud retry, as before.

Pages with no text at all still fail the PDF (`the PDF has no text in it: scanned pages, perhaps`). When some pages have text and others do not, the result succeeds and carries a warning such as `2 pages had no text; they may be scans and need OCR` in the JSON (`warning` field) and on stderr for the CLI (`scrape`, `crawl`). A warning does not set `blocked: true`; blocked pages (bot checks, 4xx/5xx refusals) keep their own `blocked: true` and warning.

`crawl` follows PDF links only with `--pdf`; without it, `.pdf` links are skipped as before. Tests: `blood test` runs the pure PDF tests and skips the ones needing `pdftotext` when it is absent; `sh tests/pdf_limits.sh ./fcb` prints a skip message if `pdftotext` is missing; `python3 tests/serve_pdf.py ./fcb` uses stand-in scripts on loopback.

## Limits

- **TLS 1.3 only.** TLS 1.2-only sites fail locally. Cloud fallback may help for `scrape` and `serve`.
- **Strict HTTP/1.1 parser.** Some servers' replies are rejected as malformed (`bad reply at byte N`). No HTTP/2 client.
- **No JavaScript rendering or Office files locally. PDFs are read only with `--pdf`** (see [PDFs](#pdfs)). A JavaScript-heavy page may return incomplete Markdown without triggering a retry.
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
blood test          # ok ... passed=52 failed=0 (PDF tests that need pdftotext skip if it is missing)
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
| `pdf.blood` | PDF to text through `pdftotext` |
| `tests/*_hostile.py` | sites, addresses and callers that misbehave, on loopback: `python3 tests/crawl_hostile.py ./fcb` |
| `tests/mini.pdf`, `tests/pdf_limits.sh`, `tests/serve_pdf.py` | PDF sample, limits/hygiene with stand-in programs, and serve PDF concurrency on loopback |
| `roots.blood` | Mozilla's CA certificates, generated by `tools/mkroots.py` |
| `suffixes.blood` | the Public Suffix List and its lookup, generated by `tools/mksuffixes.py` |
| `charset_tables.blood` | The WHATWG charset tables, generated by `tools/mkcharsets.py` |
| `*_tests.blood` | unit tests |
