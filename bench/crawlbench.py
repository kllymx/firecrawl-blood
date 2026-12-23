import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
ORIGIN = "http://127.0.0.1:8900/"
ENV = dict(os.environ, FIRECRAWL_CLOUD="off", FIRECRAWL_LOCAL_BROWSER="never")
ENV.pop("FIRECRAWL_API_KEY", None)
ENV.pop("FIRECRAWL_API_URL", None)


def timestamps():
    with urllib.request.urlopen(ORIGIN + "__times", timeout=10) as response:
        return json.load(response)


def measure(binary, folder, workers, live):
    url = "https://docs.firecrawl.dev/" if live else ORIGIN
    limit = (100 if workers == 8 else 2000) if live else 5000
    cmd = [
        binary,
        "crawl",
        url,
        "--limit",
        str(limit),
        "--concurrency",
        str(workers),
        "--out",
        folder,
    ]
    if not live:
        cmd.append("--entire-domain")
        timestamps()
    start = time.time_ns() / 1e6
    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, env=ENV) as process:
        _, status, usage = os.wait4(process.pid, 0)
        elapsed = time.time_ns() / 1e6 - start
        process.returncode = os.waitstatus_to_exitcode(status)
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, cmd)
    result = {
        "total_ms": round(elapsed, 1),
        "cpu_s": round(usage.ru_utime + usage.ru_stime, 2),
        "rss_mb": round(
            usage.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024), 1
        ),
        "files": len(list(folder.glob("*.md"))),
        "status": status,
    }
    if not result["files"]:
        raise RuntimeError(f"{binary} did not write any Markdown")
    if not live:
        result["hits"] = [round(t - start, 1) for t in timestamps()]
    return result


def compare(tools, workers, rounds, live):
    runs = {name: [] for name, _ in tools}
    for index in range(1 if live else 0, rounds + 1):
        with tempfile.TemporaryDirectory() as tmp:
            for name, binary in tools if index % 2 else tools[::-1]:
                result = measure(binary, Path(tmp) / name, workers, live)
                if index:
                    runs[name].append(result)
                if live:
                    time.sleep(3)
            if not live and workers == 32 and index == rounds:
                subprocess.run(
                    [
                        sys.executable,
                        HERE / "qual.py",
                        Path(tmp) / "fcb",
                        Path(tmp) / "local",
                    ],
                    check=True,
                )
    output = {}
    for name, samples in runs.items():
        times = [s["total_ms"] for s in samples]
        print(name, workers, "workers, median", statistics.median(times), "ms")
        output[name] = dict(
            samples[times.index(sorted(times)[len(times) // 2])],
            runs=[{k: v for k, v in s.items() if k != "hits"} for s in samples],
        )
    prefix = "live" if live else "crawl"
    (OUT / f"{prefix}_c{workers}.json").write_text(json.dumps(output) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("fcb")
    parser.add_argument("local")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    OUT.mkdir(exist_ok=True)
    for workers in (8, 32):
        compare(
            [("fcb", args.fcb), ("local", args.local)], workers, args.rounds, args.live
        )
