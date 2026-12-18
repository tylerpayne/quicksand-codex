// Validate every content-addressed blob before releasing the source downloads.
import { createReadStream, statSync } from "node:fs";
import { createHash } from "node:crypto";
import { resolve } from "node:path";
import { read } from "./inventory.mjs";

const root = resolve(process.argv[2] ?? ".work/image");
const index = read(root + "/index.json").manifests[0];
const summary = read(process.argv[3] ?? ".work/image-summary.json");
if (index.digest !== summary.image) throw Error("Unexpected manifest digest");

async function check({ digest, size }) {
  if (!/^sha256:[0-9a-f]{64}$/.test(digest)) throw Error("Bad digest");
  const path = root + "/blobs/sha256/" + digest.slice(7);
  const hash = createHash("sha256");
  for await (const chunk of createReadStream(path, { highWaterMark: 1024 ** 2 })) {
    hash.update(chunk);
  }
  if ("sha256:" + hash.digest("hex") !== digest || statSync(path).size !== size) {
    throw Error("Corrupt blob " + digest);
  }
  return path;
}
const manifest = read(await check(index));
const config = read(await check(manifest.config));
if (manifest.layers.length !== 24 || config.architecture !== "arm64") {
  throw Error("Unexpected layer count or architecture");
}
for (const layer of manifest.layers) await check(layer);
console.log("Verified manifest, config and all 24 layers", index.digest);
