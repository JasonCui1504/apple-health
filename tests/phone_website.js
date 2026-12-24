// A stand-in for Vercel, Upstash Redis and Apple's notification service, for test_phone.py.
//   node phone_website.js <site folder> <port>
// It runs the real files from the site's api folder. Extra addresses for the tests:
//   /_test  -> {pushes: [...], redis: {...}}      POST /_test/status -> what the push service answers next
"use strict";
const crypto = require("crypto"), fs = require("fs"), http = require("http"), path = require("path");
const [site, port] = [path.resolve(process.argv[2]), Number(process.argv[3])];
const store = new Map(), pushes = [];
let pushStatus = 201;
if (!process.env.NO_DATABASE && !process.env.UPSTASH_REDIS_REST_URL) { process.env.KV_REST_API_URL = "https://redis.test"; process.env.KV_REST_API_TOKEN = "t"; }

const hash = (k) => { if (!store.has(k)) store.set(k, new Map()); return store.get(k); };
const redis = {
  GET: (k) => store.get(k) ?? null,
  SET: (k, v, ...o) => (o.includes("NX") && store.has(k) ? null : (store.set(k, v), "OK")),
  DEL: (k) => Number(store.delete(k)),
  HLEN: (k) => hash(k).size,
  HGET: (k, f) => hash(k).get(f) ?? null,
  HGETALL: (k) => [...hash(k)].flat(),
  HSET: (k, ...v) => { for (let i = 0; i < v.length; i += 2) hash(k).set(v[i], v[i + 1]); return v.length / 2; },
  HDEL: (k, ...f) => f.filter((x) => hash(k).delete(x)).length,
};
globalThis.fetch = async (url, options) => {
  if (url === "https://redis.test/pipeline") {
    if (options.headers.Authorization !== "Bearer t") return new Response("{}", { status: 401 });
    return new Response(JSON.stringify(JSON.parse(options.body).map(([c, ...a]) => ({ result: redis[c](...a) }))));
  }
  if (url.startsWith("https://console.upstash.com")) return new Response("<html>", { status: 200 });
  pushes.push({ url, headers: options.headers, body: Buffer.from(options.body).toString("base64url") });
  return new Response(pushStatus < 300 ? null : "refused", { status: pushStatus });
};

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png" };
const headers = JSON.parse(fs.readFileSync(path.join(site, "vercel.json"))).headers[0].headers;
http.createServer(async (req, res) => {
  const { pathname } = new URL(req.url, "http://x");
  for (const { key, value } of headers) res.setHeader(key, value);
  if (pathname === "/_test/status") { pushStatus = Number(new URL(req.url, "http://x").searchParams.get("is")); return res.end(); }
  if (pathname === "/_test") {
    return res.end(JSON.stringify({ pushes, redis: Object.fromEntries([...store].map(([k, v]) => [k, v instanceof Map ? Object.fromEntries(v) : v])) }));
  }
  if (["/api/phone", "/api/remind"].includes(pathname)) return require(path.join(site, pathname + ".js"))(req, res);
  let file = path.join(site, pathname);
  if (!file.startsWith(site)) return res.writeHead(404).end();
  if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, "index.html");
  if (!fs.existsSync(file)) return res.writeHead(404).end();
  res.setHeader("Content-Type", TYPES[path.extname(file)] || "text/plain");
  res.end(fs.readFileSync(file));
}).listen(port, "127.0.0.1", () => console.log("ready"));
