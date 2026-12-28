# Benchmarks

[README](README.md) · [Guide](GUIDE.md) · [Measurements](bench/results/)

The charts and the main tables are from 0.3.0. [0.3.1 is measured next to it](#031-next-to-030) below.

**11.2× the throughput on saved pages. Less than a second apart on the live docs.** The first test sends one API request per page. The second discovers links, fetches pages over the internet and writes Markdown to disk.

![Scrape API throughput on saved pages and crawl time on the live docs](media/benchmarks.png)

December 23, 2026. fcb 0.3.0 and [Firecrawl Local 0.1.1](https://github.com/firecrawl/firecrawl/tree/25528c1c5e872a67638ddabebeffc331f6d77db2/apps/local), built with Blood 0.0.20 and Rust 1.99.1 respectively. Cloud retries and browser rendering off. The charts use an 18-core M5 Max MacBook Pro running macOS 27.2. All times are medians unless noted.

## Saved pages

The origin served 1,478 pages of docs.firecrawl.dev (490 MB of HTML) from memory over loopback. No internet requests during the timed runs.

| M5 Max | fcb (Blood) | Firecrawl Local (Rust) |
|---|---:|---:|
| Scrape API, 64 in flight | 10,993 pages/s | 980 pages/s |
| Scrape API, 16 in flight | 9,837 pages/s | 1,019 pages/s |
| Server RSS, idle | 8.5 MiB | 10.7 MiB |
| Server RSS, after load | 51.5 MiB | 940.7 MiB |
| Crawl to disk, 8 workers | 0.26 s | 2.84 s |
| Crawl to disk, 32 workers | 0.25 s | 1.53 s |
| Peak RSS, 8-worker crawl | 53 MiB | 273 MiB |

**API.** [Server measurements](bench/results/0.3.0/macos-m5max/serve.txt) record `POST /v2/scrape` on ports 3911 (fcb) and 3912 (Local). Each server got 500 warm-up requests, then five rounds of 1,478 requests at each concurrency, for 15,280 total. The chart takes the median of the five `rps` values at 64. RSS is resident memory, not a leak measurement. The original logs label it MB but divide KiB by 1,024.

**Crawl.** One warm-up and nine measured runs per tool, alternating order. The [8-worker replay](bench/results/0.3.0/macos-m5max/crawl_c8.json) uses the middle run by elapsed time for each tool. Bars follow the origin's successful page requests, not files written. The clock includes process startup and file output. Local wrote 1,530 files including error pages; fcb wrote 1,478. [32-worker rows](bench/results/0.3.0/macos-m5max/crawl_c32.json) contain wall seconds, CPU seconds, peak RSS in MiB, file count and exit status.

**Another machine.** On a [4-core Linux VM](bench/results/0.3.0/linux-vm/), the 8-worker crawl took 0.955 s vs 16.57 s across five runs. Post-load server RSS was 92.5 vs 250.0 MiB. The memory gap was much smaller there.

## Live pages

| M5 Max, cloud off | fcb | Local |
|---|---:|---:|
| [Full docs crawl](bench/results/0.3.0/macos-m5max/live.json), 32 workers | 5.1 s | 5.9 s |
| Files written | 1,538 | 1,544 |
| [First 100 pages](bench/results/0.3.0/macos-m5max/live_crawl_c8_l100.json), 8 workers | 1.38 s | 1.34 s |
| [Usable homepages](bench/results/0.3.0/macos-m5max/reach-summary.json) out of 300 | 147 | 167 |

The full crawl combines two batches of five runs per tool, with a 2,000-page limit. The shorter crawl uses five runs; each row lists wall seconds, CPU seconds, peak RSS in MiB and file count. Network conditions and site content change. These are snapshots, not guarantees.

Local handled more sites. A homepage counted if the response indicated success, wasn't flagged as blocked and contained more than 50 characters of Markdown after trimming. Only aggregate counts are included, not the third-party domain list or site responses. That sample isn't reproducible from this repository.

These are different implementations, not a language benchmark. fcb uses a simpler HTML scanner, returns less metadata, and uses TLS 1.3 by default with TLS 1.2 opt-in (`--tls12`). Local can also render JavaScript and parse PDFs. See [limits](GUIDE.md#limits).

## Size and build

| macOS arm64 | fcb | Local |
|---|---:|---:|
| Binary | 3.0 MB | 19.9 MB |
| Clean release build | 4.37 s | 188.65 s |
| One-line rebuild | 2.46 s | 90.43 s |

[Build measurements](bench/results/0.3.0/macos-m5max/build.txt). fcb's clean time is the mean of two runs after dependency fetch; its rebuild is the median of three. Local uses one measurement per profile from the same unchanged Rust revision. Its shipped release profile uses fat LTO. Without LTO, Local took 95.08 s clean and 5.38 s to rebuild. File sizes use decimal MB.

## 0.3.1 next to 0.3.0

December 26, 2026. Same M5 Max and same saved pages, with 0.3.0, 0.3.1 (Blood 0.0.24) and Local 0.1.1 taking turns. **Other work was running on the machine this time.** That slows Local more than fcb, because Local uses about 15 times the CPU per page, so compare the two fcb columns here and use the tables above for Local.

| M5 Max, busy | fcb 0.3.0 | fcb 0.3.1 | Local 0.1.1 |
|---|---:|---:|---:|
| Scrape API, 64 in flight | 10,516 pages/s | 10,638 pages/s | 758 pages/s |
| Scrape API, 16 in flight | 9,113 pages/s | 10,029 pages/s | 756 pages/s |
| Server RSS, idle | 8.5 MiB | 6.0 MiB | 10.6 MiB |
| Server RSS, after load | 52.3 MiB | 39.5 MiB | 957.2 MiB |
| Crawl to disk, 8 workers | 0.27 s | 0.27 s | 2.78 s |
| Crawl to disk, 32 workers | 0.26 s | 0.27 s | 1.67 s |
| Peak RSS, 8-worker crawl | 52 MiB | 45 MiB | 274 MiB |
| Live, full docs crawl, 32 workers | 4.4 s | 4.9 s | 4.9 s |
| Live, first 100 pages, 8 workers | 1.10 s | 1.16 s | 1.17 s |
| Usable homepages out of 300 | 145 | 147 | 165 |
| Binary | 3.0 MB | 3.4 MB | 19.9 MB |

The API row is the median of ten rounds of 1,478 requests, and the saved-page crawls of nine runs. The live full crawl is the median of ten runs, the shorter one of five. [All results](bench/results/0.3.1/macos-m5max/).

- **The live full crawl is about half a second slower than 0.3.0.** Most of that seems to be the second request for a missing page: a build without it took 4.7 s, against 4.6 s for 0.3.0 and 5.1 s for 0.3.1 in the same eight rounds. The second request is what makes sites like react.dev work.
- **A few live crawls stalled.** Three of 66 by fcb, two with 0.3.0 and one with 0.3.1, waited about 30 s on one request before they finished with every page. The cause isn't known yet. Local had none in 15.
- **Homepages vary from run to run.** An earlier run gave 147, 144 and 166. The rule also counts error pages with enough text. Without those, the second run gives 123, 135 and 153. 0.3.0 sent its User-Agent header twice, and some servers, such as bing.com, answer 400 to that.
- **Builds** took 6.0 to 8.0 s clean and 2.2 to 2.4 s after a one-line edit.

## Run it yourself

Install [Bun](https://bun.sh), Python 3.9+, curl, [fcb](README.md#install) and [Firecrawl Local](https://github.com/firecrawl/firecrawl/tree/main/apps/local#install). For the closest comparison, build the linked Rust revision. From the repository root:

```sh
bash bench/speed.sh "$PWD/fcb" "$(command -v firecrawl-local)"
```

The first run downloads the current public docs sitemap and pages once into `bench/corpus/`. Allow several GB of free space. The script serves the snapshot on 127.0.0.1:8900 and starts both APIs on loopback ports 3911 and 3912 with private targets allowed. Only run on a trusted machine. Results go to `bench/out/`. The snapshot isn't redistributed, so page counts and timings will vary.

For an optional live comparison, the following makes real requests to docs.firecrawl.dev. Use only with permission. Start with one round per tool at each page limit:

```sh
python3 bench/crawlbench.py "$PWD/fcb" "$(command -v firecrawl-local)" --live --rounds 1
```
