// Serves a saved site from memory: pages, sitemap.xml, robots.txt. usage: bun origin.ts <corpus dir> <port>
const [dir, port] = [process.argv[2], Number(process.argv[3] ?? 8900)];
const idx: { ok: boolean; file: string; url: string }[] = await Bun.file(
  `${dir}/index.json`,
).json();
const pages = new Map<string, { raw: Uint8Array; gz: Uint8Array }>();
for (const x of idx) {
  if (!x.ok || !/^docs\/\d+\.html$/.test(x.file)) continue;
  const raw = new Uint8Array(await Bun.file(`${dir}/${x.file}`).arrayBuffer());
  const p = new URL(x.url).pathname.replace(/(.)\/$/, "$1");
  pages.set(p, { raw, gz: Bun.gzipSync(raw, { level: 6 }) });
}
if (!pages.size) throw new Error("Empty corpus");
const base = `http://127.0.0.1:${port}`;
const sitemap = `<?xml version="1.0"?><urlset>${[...pages.keys()].map((p) => `<url><loc>${base}${p}</loc></url>`).join("")}</urlset>`;
let times: number[] = [];
Bun.serve({
  hostname: "127.0.0.1",
  port,
  fetch(req) {
    const p = new URL(req.url).pathname;
    if (p === "/robots.txt")
      return new Response(
        `User-agent: *\nAllow: /\nSitemap: ${base}/sitemap.xml\n`,
      );
    if (p === "/sitemap.xml")
      return new Response(sitemap, {
        headers: { "content-type": "application/xml" },
      });
    if (p === "/__times") {
      const t = times;
      times = [];
      return Response.json(t);
    }
    if (p === "/" && !pages.has("/"))
      return Response.redirect(`${base}/introduction`, 307);
    const e = pages.get(p) ?? pages.get(p.replace(/(.)\/$/, "$1"));
    if (!e) return new Response("not found", { status: 404 });
    times.push(Date.now());
    const gz =
      !process.env.PLAIN &&
      (req.headers.get("accept-encoding") ?? "").includes("gzip");
    return new Response(gz ? e.gz : e.raw, {
      headers: {
        "content-type": "text/html; charset=utf-8",
        ...(gz ? { "content-encoding": "gzip" } : {}),
      },
    });
  },
});
console.log(
  `${pages.size} pages, ${[...pages.values()].reduce((a, b) => a + b.raw.length, 0)} bytes, ${[...pages.values()].reduce((a, b) => a + b.gz.length, 0)} gz on ${port}`,
);
