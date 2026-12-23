# usage: qual.py FCB_OUT LOCAL_OUT   word overlap between two crawl --out folders (Local is the reference)
import collections
import re
import statistics
import sys
from pathlib import Path


def load(d):
    r = {}
    for f in Path(d).glob("*.md"):
        t = f.read_text(encoding="utf8", errors="replace")
        m = re.match(r'---\nurl: "?(.*?)"?\n', t)
        u = m.group(1).rstrip("/")
        body = t.split("\n---\n", 1)[1]
        r[u] = body
    return r


def words(t):
    t = re.sub(r"\]\([^)]*\)", "]", t)
    return collections.Counter(re.findall(r"\w+", t.lower()))


a, b = load(sys.argv[1]), load(sys.argv[2])
common = sorted(set(a) & set(b))
print(
    len(a),
    len(b),
    "common",
    len(common),
    "only fcb",
    len(set(a) - set(b)),
    "only local",
    len(set(b) - set(a)),
)
if not common:
    raise SystemExit("No pages in common")
recall = []
precision = []
for u in common:
    x, y = words(a[u]), words(b[u])
    o = sum((x & y).values())
    nx, ny = sum(x.values()), sum(y.values())
    recall.append(o / ny if ny else 1)
    precision.append(o / nx if nx else 1)
print(
    f"Mean word recall {statistics.mean(recall):.4f}, precision {statistics.mean(precision):.4f}"
)
