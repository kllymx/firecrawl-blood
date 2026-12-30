[![BloodPkg](https://bloodpkg.org/badge/kllymx/firecrawl-blood.svg)](https://bloodpkg.org/pkg/kllymx/firecrawl-blood/)

![Firecrawl Local, rebuilt in Blood](media/blood.png)

<p align="center">
  <a href="#install"><strong>Install fcb</strong></a> ·
  <a href="#what-runs-where">What runs where</a> ·
  <a href="GUIDE.md">CLI guide</a> ·
  <a href="BENCHMARKS.md">Reproduce the benchmarks</a> ·
  <a href="https://github.com/firecrawl/firecrawl/tree/main/apps/local">Official Firecrawl Local</a>
</p>

> “May 2027 be the year of the Blood rewrite.”  
> [Kit Langton, December 22, 2026](https://x.com/kitlangton/status/2135472599459320165)

Couldn't wait.

I rewrote [Firecrawl Local](https://github.com/firecrawl/firecrawl/tree/main/apps/local) in [Blood](https://blood-lang.org/): `scrape`, `crawl`, `map`, the Firecrawl API with `serve`, and tools for AI agents with `mcp`. The result is `fcb`, an 8.8 MB binary on Apple Silicon. Naturally, I used it to scrape Blood.

```sh
./fcb scrape https://blood-lang.org --markdown
```

Pages and documents are fetched and cleaned on your machine. Web `search`, pages that block local fetches, and [Alexandria](https://alexandria.firecrawl.dev/) data providers (`find-tools`, `data`, and account MCP tools) run on [Firecrawl Cloud](#what-runs-where), which you can turn off with `FIRECRAWL_CLOUD=off`.

This is a personal experiment, not an official release. **For the supported Rust CLI, [install Firecrawl Local](https://github.com/firecrawl/firecrawl/tree/main/apps/local#install).**

## The race

1,478 saved docs pages. Same M5 Max. Eight workers each. Both writing Markdown to disk.

![Real-time replay of the median local crawl: Rust Local finished in 2.84 seconds, fcb in 0.26 seconds.](media/race.gif)

The bars replay [request timestamps](bench/results/0.3.0/macos-m5max/crawl_c8.json) from the local server. The clocks stop when each process exits. Local also writes the site's 404 pages. At 32 workers the gap narrows to 1.53 s vs 0.25 s.

The video, the chart and the speeds here are from 0.3.0. On the same saved pages, 0.4.0 answers 11,998 pages/s, as many as 0.3.3 next to it: [later versions](BENCHMARKS.md#040-next-to-033).

## What about the live web?

The Scrape API hit **10,993 pages/s** on saved pages served from memory with 64 requests in flight. On the live site, the full docs crawls finished **0.8 seconds apart**. For 100 live pages, Rust Local finished just ahead: 1.34 s vs 1.38 s.

![Scrape API on saved pages: Blood 10,993 pages per second, Rust Local 980. Live docs crawl: Blood 5.1 seconds, Rust Local 5.9.](media/benchmarks.png)

This compares two implementations, not two languages. `fcb` doesn't render JavaScript. [Full results, tradeoffs and scripts](BENCHMARKS.md).

## Install

Blood is pre-alpha and its TLS stack is unaudited. Use public pages only. **Firecrawl Cloud is on by default** for web search, Alexandria data providers, and retries on blocked pages or scanned PDFs (private/local addresses are never sent; set `FIRECRAWL_CLOUD=off` to keep everything on this machine). `scrape` and `serve` may send the full URL to Firecrawl Cloud on retry. Read the [safety notes](GUIDE.md#safety) before using it.

Download the file for your platform and `SHA256SUMS` from [the v0.6.0 release](https://github.com/kllymx/firecrawl-blood/releases/tag/v0.6.0). [What changed](CHANGELOG.md). No Blood compiler or API key is needed to start scraping or searching.

| Platform | File | Needs |
|---|---|---|
| macOS, Apple Silicon | `fcb-macos-arm64` | macOS 15 or newer |
| Linux x86-64 | `fcb-linux-x86_64` | glibc 2.34+, a Haswell or newer CPU (x86-64-v3) |
| Linux arm64 | `fcb-linux-arm64` | glibc 2.34+ |

From the download directory, verify the file before running it. On macOS with Apple Silicon:

```sh
grep ' fcb-macos-arm64$' SHA256SUMS | shasum -a 256 -c - &&
  install -m 755 fcb-macos-arm64 ./fcb
```

The macOS binary is ad-hoc signed, not notarized. If macOS blocks it, use the [source build](GUIDE.md#build-from-source) instead.

On Linux:

```sh
(
case "$(uname -m)" in
  x86_64) file=fcb-linux-x86_64 ;;
  aarch64|arm64) file=fcb-linux-arm64 ;;
  *) echo "Unsupported architecture" >&2; exit 1 ;;
esac
grep " $file\$" SHA256SUMS | sha256sum -c - &&
  install -m 755 "$file" ./fcb
)
```

Try the command from the video:

```sh
./fcb --version
./fcb scrape https://blood-lang.org --markdown
```

You should see `fcb 0.6.0` followed by the Blood homepage as Markdown. The executable stays in this directory and does not replace `firecrawl-local`.

There is no Windows or Intel Mac download. fcb does [build and run on Windows](GUIDE.md#windows), on x64 and ARM64.

## Try it

```sh
./fcb scrape https://example.com --markdown
./fcb crawl https://docs.firecrawl.dev --limit 10 --out docs
./fcb map https://docs.firecrawl.dev --limit 10
./fcb serve --port 3002

./fcb search "blood programming language"          # Firecrawl Cloud web search (no account needed)
./fcb login                                        # free Firecrawl sign-in for Alexandria
./fcb find-tools "company filings"                 # discover Alexandria data providers
./fcb data fred series/observations --options '{"series_id":"CPIAUCSL"}'
```

`serve` starts the Firecrawl v2 API on `127.0.0.1` and forwards `/v2/search` and other cloud routes to Firecrawl Cloud. `./fcb init` adds Firecrawl's MCP tools (local scrape, crawl, map, and document parsing plus Cloud search and Alexandria) to Claude Code, Claude Desktop, Cursor, Windsurf, Gemini CLI, and Codex. See the [CLI and Python SDK examples](GUIDE.md#use), [build from source](GUIDE.md#build-from-source) or read the [limits](GUIDE.md#limits).

## What runs where

Scraping, crawling, mapping, and PDF/Office parsing run on your machine. `crawl` and `map` never ask Firecrawl Cloud. When your machine can't get a page or read a file, `scrape` and `serve` send its full URL there and retry. `serve` also passes on the API routes it doesn't run itself, such as `/v2/search` and `/v2/parse`.

Three things run on [Firecrawl Cloud](GUIDE.md#firecrawl-cloud) because a laptop does not have the index, the network, or the data providers:

| Feature | How to use it | Account needed |
|---|---|---|
| **Web search** | `fcb search`, `/v2/search` via `serve`, `firecrawl_search` in MCP | No, keyless search is rate limited |
| **Pages that refuse your machine** | Automatic fallback on `scrape` and `serve` for blocked pages and scanned PDFs (`"source": "firecrawl-cloud"`) | No |
| **Alexandria data providers** | `fcb find-tools`, `fcb data`, plus `alexandria_library_*`, `people_company_*`, `jobs_search`, `shopping_search`, and `firecrawl_research_*` in MCP | Yes, a free Firecrawl account via `fcb login` |

`fcb login` opens your browser and saves your API key in the same place as the Firecrawl CLI and official Rust `firecrawl-local`, so signing in once works across all three. Restart your AI tool after signing in so `fcb mcp` lists the Alexandria and account tools.

Control the hand-off with `FIRECRAWL_CLOUD`:

| Value | Effect |
|---|---|
| `auto` (default) | Search, blocked-page/scanned-PDF fallback, and Alexandria all work |
| `search` | Only web search goes to Firecrawl Cloud |
| `off` | Nothing goes to Firecrawl Cloud |

## License

[AGPL-3.0](LICENSE). I ported the cleaning rules and file layout from [Firecrawl Local](https://github.com/firecrawl/firecrawl/tree/main/apps/local).

Binaries include the Blood standard library and its `http`, `html` and `regex` packages (MIT, Copyright (c) 2026 Anomaly), Mozilla's CA certificate list (MPL-2.0, from [curl.se/ca](https://curl.se/docs/caextract.html)), the Public Suffix List (MPL-2.0, from [publicsuffix.org](https://publicsuffix.org/list/)), tables from the [WHATWG Encoding Standard](https://encoding.spec.whatwg.org/) (BSD 3-Clause, Copyright (c) WHATWG), rules for Office files from [anydoc](https://github.com/firecrawl/anydoc) (MIT, Copyright (c) 2026 Sideguide Technologies Inc.), symbol font tables from [dingbat-to-unicode](https://github.com/mwilliamson/dingbat-to-unicode) (BSD 2-Clause, Copyright (c) 2021 Michael Williamson) and [Apache OpenOffice](https://www.openoffice.org) (Apache-2.0), glyph names, character maps and font metrics from [Adobe](https://github.com/adobe-type-tools) (BSD 3-Clause, with Adobe's own notice for the metrics of the 14 standard PDF fonts), character data from [Unicode](https://www.unicode.org) (Unicode License), and the tool descriptions of [firecrawl-mcp](https://github.com/firecrawl/firecrawl-mcp-server) (MIT, Copyright (c) 2025 vrknetha). Notices are in [licenses/](licenses/).
