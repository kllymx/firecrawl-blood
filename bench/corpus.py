# Saves every page in docs.firecrawl.dev's sitemap to corpus/docs, for origin.ts to serve.
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def get(u):
    request = urllib.request.Request(u, headers={"User-Agent": "fcb-bench"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


corpus = Path("corpus")
(corpus / "docs").mkdir(parents=True, exist_ok=True)
urls = re.findall(
    r"<loc>(https://docs\.firecrawl\.dev/[^<]*)</loc>",
    get("https://docs.firecrawl.dev/sitemap.xml").decode(),
)


def one(a):
    i, u = a
    f = f"docs/{i:04d}.html"
    try:
        html = get(u)
    except OSError:
        return {"url": u, "file": f, "ok": False}
    (corpus / f).write_bytes(html)
    return {"url": u, "file": f, "ok": True}


with ThreadPoolExecutor(8) as ex:
    rows = list(ex.map(one, enumerate(urls)))
count = sum(r["ok"] for r in rows)
if not count:
    raise SystemExit("No pages downloaded from the docs sitemap")
(corpus / "index.json").write_text(json.dumps(rows))
print(count, "pages saved out of", len(rows))
