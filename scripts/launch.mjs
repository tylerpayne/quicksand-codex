// Serve only the pinned manifest and content-addressed blobs on ephemeral loopback.
// Shuts down automatically after Quicksand imports the local image.
import { createServer } from "node:http";
import { spawn } from "node:child_process";
import {
  readFileSync,
  createReadStream,
  statSync,
  statfsSync,
  writeFileSync,
  mkdirSync,
} from "node:fs";
import { once } from "node:events";
import { resolve } from "node:path";
import { read } from "./inventory.mjs";

const root = resolve(".work/image/blobs/sha256");
const summary = read(".work/image-summary.json");
const manifest = read(".work/derived-manifest.json");
const types = new Map(
  [manifest.config, ...manifest.layers].map((x) => [x.digest, x.mediaType]),
);
const serve = createServer((request, response) => {
  const path = request.url;
  if (path === "/v2/") {
    response.end("{}");
    return;
  }
  const dg = path.split("/").pop();
  const index = path === "/v2/codex-bench/manifests/" + summary.image;
  if (!index && !(types.has(dg) && path === "/v2/codex-bench/blobs/" + dg)) {
    response.writeHead(404).end();
    return;
  }
  const file = resolve(root, dg.slice(7));
  response.writeHead(200, {
    "Content-Type": index ? manifest.mediaType : types.get(dg),
    "Docker-Content-Digest": dg,
    "Content-Length": statSync(file).size,
  });
  if (request.method === "HEAD") response.end();
  else
    createReadStream(file)
      .on("error", (err) => response.destroy(err))
      .pipe(response);
});
const local = resolve(".work/home");
mkdirSync(local, { recursive: true });
const env = { ...process.env, QUICKSAND_HOME: local };
const now = () => new Date().toISOString();
const free = () => {
  const disk = statfsSync(".");
  return disk.bavail * disk.bsize;
};
const guard = 8 * 1024 ** 3;
const { compressed, files, entries } = summary.after;
if (files > 16 * 1024 ** 3 || entries > 500000)
  throw Error("Image too large for stock Quicksand");
const projected = compressed + 2 * files + entries * 7552 + 768 * 1024 ** 2;
console.log(now(), { projectedAdditional: projected, freeBytes: free() });
if (projected + guard > free())
  throw Error("Not enough disk headroom for import");
serve.listen(0, "127.0.0.1");
await once(serve, "listening");
try {
  const image =
    "127.0.0.1:" + serve.address().port + "/codex-bench@" + summary.image;
  console.log(now(), image);
  writeFileSync(".work/reference", image + "\n");
  const first = performance.now();
  const proc = spawn(
    "uvx",
    [
      "quick-sandbox@0.17.0",
      "run",
      "--no-network",
      "--timeout",
      "30",
      image,
      "python",
      "-",
    ],
    { env, stdio: ["pipe", "pipe", "inherit"] },
  );
  console.log(now(), "PID", proc.pid);
  const result = once(proc, "close");
  const cancel = () => proc.kill("SIGTERM");
  process.once("SIGTERM", cancel);
  process.once("SIGINT", cancel);
  const max = setTimeout(cancel, 900000);
  const monitor = setInterval(() => {
    console.log(now(), "free", free(), "bytes");
    if (free() < guard) cancel();
  }, 15000);
  let out = "",
    toOutput;
  proc.stdout.on("data", (data) => {
    toOutput ??= performance.now() - first;
    process.stdout.write(data);
    out += data.toString();
  });
  proc.stdin.end(readFileSync("scripts/probe.py"));
  const [status, signal] = await result.finally(() => {
    clearTimeout(max);
    clearInterval(monitor);
  });
  const elapsed = performance.now() - first;
  console.log(now(), { status, signal, elapsed, toOutput });
  if (status !== 0 || !out.includes("Python 3.14.4 on Linux"))
    throw Error("Failed guest verification");
  writeFileSync(
    ".work/first.json",
    JSON.stringify(
      { at: now(), image, status, toOutput, elapsed, out },
      null,
      2,
    ) + "\n",
  );
} finally {
  serve.close();
  serve.closeAllConnections();
}
