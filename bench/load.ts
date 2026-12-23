const [port, conc, count] = process.argv.slice(2).map(Number);
const xml = await (await fetch("http://127.0.0.1:8900/sitemap.xml")).text();
const urls = [...xml.matchAll(/<loc>(.*?)<\/loc>/g)].map((m) => m[1]);
if (
  !urls.length ||
  urls.some((url) => new URL(url).origin !== "http://127.0.0.1:8900")
) {
  throw new Error("Expected a nonempty loopback sitemap");
}
const total = count ?? urls.length;
let i = 0,
  ok = 0,
  bad = 0,
  bytes = 0;
const lat: number[] = [];
async function w() {
  while (i < total) {
    const u = urls[i++ % urls.length];
    const t = performance.now();
    const r = await fetch(`http://127.0.0.1:${port}/v2/scrape`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ url: u }),
    });
    const b = await r.text();
    lat.push(performance.now() - t);
    bytes += b.length;
    if (r.ok && b.includes('"success":true')) ok++;
    else bad++;
  }
}
const t0 = performance.now();
await Promise.all(Array.from({ length: conc }, w));
const s = (performance.now() - t0) / 1000;
lat.sort((a, b) => a - b);
console.log(
  JSON.stringify({
    port,
    conc,
    ok,
    bad,
    seconds: +s.toFixed(3),
    rps: Math.round(ok / s),
    p50: +lat[lat.length >> 1].toFixed(2),
    p99: +lat[Math.floor(lat.length * 0.99)].toFixed(2),
    MB: +(bytes / 1e6).toFixed(1),
  }),
);
if (bad) process.exitCode = 1;
