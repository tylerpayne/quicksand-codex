// Build a Docker schema 2 image by pruning alternate language versions before
// Quicksand's import. Files are never extracted to the host filesystem.
import { spawn } from "node:child_process";
import {
  createReadStream,
  createWriteStream,
  existsSync,
  linkSync,
  mkdirSync,
  readFileSync,
  renameSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { createHash } from "node:crypto";
import { createGzip } from "node:zlib";
import { pipeline } from "node:stream/promises";
import { once } from "node:events";
import { manifest, source, read, scan } from "./inventory.mjs";

const original = read(".work/arm64-config.json");
const totals = read(".work/source-sizes.json");
const blobs = ".work/image/blobs/sha256/";
mkdirSync(blobs, { recursive: true });
const plan = existsSync(".work/plan.json") ? read(".work/plan.json") : {};
const digest = (buf) =>
  "sha256:" + createHash("sha256").update(buf).digest("hex");
const put = (name, obj) =>
  writeFileSync(name, JSON.stringify(obj, null, 2) + "\n");
const dest = (dg) => blobs + dg.substring(7);
async function fileHash(name) {
  const hash = createHash("sha256");
  for await (const part of createReadStream(name, { highWaterMark: 1024 ** 2 }))
    hash.update(part);
  return "sha256:" + hash.digest("hex");
}
const parentVersions = {
  "root/.pyenv/versions": "3.14.",
  "root/.nvm/versions/node": "v24.",
  "root/.local/share/mise/installs/java": "25",
  "root/.rustup/toolchains": "1.95.0-",
  "root/.local/share/mise/installs/ruby": "3.4.4",
  "root/.local/share/mise/installs/go": "1.25.1",
  "root/.phpenv/versions": "8.5",
  "root/.local/share/swiftly/toolchains": "6.2",
  "root/.swiftly/toolchains": "6.2",
};
const omit = new Set(["tmp/php-build"]);
for (const summary of Object.values(totals)) {
  for (const path of Object.keys(summary.groups)) {
    const parent = path.slice(0, path.lastIndexOf("/"));
    const version = path.slice(parent.length + 1);
    if (parentVersions[parent] && !version.startsWith(parentVersions[parent]))
      omit.add(path);
  }
}
for (const id of manifest.layers.keys()) {
  if (!totals[id] || (plan[id] && existsSync(dest(plan[id].digest)))) continue;
  const src = source(id),
    base = manifest.layers[id];
  if ((await fileHash(src)) !== base.digest)
    throw Error("Layer hash failed " + id);
  let { entries, bytes } = totals[id],
    { size, digest: hash } = base,
    diff = original.rootfs.diff_ids[id];
  const exclude = Array.from(omit).filter((p) => totals[id].groups[p]);
  if (exclude.length || id === 21) {
    // The verification layer can contain small files in old version directories.
    const args = [
      "-cf",
      "-",
      ...Array.from(omit).flatMap((p) => ["--exclude", p]),
      "@" + src,
    ];
    const child = spawn("bsdtar", args, {
      stdio: ["ignore", "pipe", "inherit"],
    });
    const check = once(child, "close");
    const payload = createHash("sha256");
    const tmp = ".work/image/layer-" + id + ".gz";
    await pipeline(
      child.stdout,
      async function* (stream) {
        for await (const part of stream) {
          payload.update(part);
          yield part;
        }
      },
      createGzip({ level: 1, mtime: 0 }),
      createWriteStream(tmp),
    );
    if ((await check)[0] !== 0) throw Error("bsdtar failed at " + id);
    diff = "sha256:" + payload.digest("hex");
    size = statSync(tmp).size;
    hash = await fileHash(tmp);
    const after = scan(tmp);
    for (const p of omit)
      if (after.groups[p]) throw Error("Unexpected payload " + p);
    bytes = after.bytes;
    entries = after.entries;
    renameSync(tmp, dest(hash));
  } else if (!existsSync(dest(hash))) {
    linkSync(src, dest(hash));
  }
  plan[id] = { digest: hash, diff, entries, bytes, size, exclude };
  console.log(
    new Date().toISOString(),
    id,
    totals[id].bytes,
    "->",
    bytes,
    "bytes /",
    entries,
    "entries",
  );
  put(".work/plan.json", plan);
}
if (Object.keys(plan).length !== manifest.layers.length) throw Error("Missing source layers");

// Publish a pinned, directly usable PATH, while keeping the upstream login scripts.
const sourceHash = digest(readFileSync("codex-universal-arm64.json"));
if (
  sourceHash !==
  "sha256:243822ac2ff9af81579d561383e55f7468825ee60d171b5ed98a5516592b349a"
)
  throw Error("This recipe is specific to the pinned ARM manifest");
const config = structuredClone(original);
const direct =
  "/root/.pyenv/versions/3.14.4/bin:/root/.nvm/versions/node/v24.15.0/bin:/root/.cargo/bin";
config.config.Env = config.config.Env.map((s) =>
  s.startsWith("PATH=") ? "PATH=" + direct + ":" + s.slice(5) : s,
);
config.config.Labels["org.opencontainers.image.base.name"] =
  "ghcr.io/openai/codex-universal";
config.config.Labels["org.opencontainers.image.base.digest"] = sourceHash;
config.config.Labels["org.opencontainers.image.title"] =
  "Codex ARM64 single-version benchmark";
const entries = Object.values(plan);
config.rootfs.diff_ids = entries.map((e) => e.diff);
config.history = entries.map((entry, id) => ({
  created_by:
    "From Codex reference layer " +
    id +
    "; trimmed " +
    entry.exclude.join(", "),
}));
const cfg = Buffer.from(JSON.stringify(config));
const output = {
  ...manifest,
  config: { ...manifest.config, digest: digest(cfg), size: cfg.length },
  layers: entries.map(({ size, digest }, id) => ({
    ...manifest.layers[id],
    size,
    digest,
  })),
};
const bytes = Buffer.from(JSON.stringify(output));
writeFileSync(dest(digest(cfg)), cfg);
writeFileSync(dest(digest(bytes)), bytes);
put(".work/image/oci-layout", { imageLayoutVersion: "1.0.0" });
put(".work/image/index.json", {
  schemaVersion: 2,
  manifests: [
    {
      mediaType: output.mediaType,
      digest: digest(bytes),
      size: bytes.length,
      platform: { os: "linux", architecture: "arm64" },
      annotations: {
        "org.opencontainers.image.ref.name": "codex-bench:single",
      },
    },
  ],
});
const sum = (a, k) => a.reduce((n, e) => n + e[k], 0);
const summary = {
  source: sourceHash,
  image: digest(bytes),
  before: {
    compressed: sum(manifest.layers, "size"),
    files: sum(Object.values(totals), "bytes"),
    entries: sum(Object.values(totals), "entries"),
  },
  after: {
    compressed: sum(entries, "size"),
    files: sum(entries, "bytes"),
    entries: sum(entries, "entries"),
  },
};
put(".work/derived-layers.json", plan);
put(".work/image-summary.json", summary);
writeFileSync(".work/derived-config.json", cfg);
writeFileSync(".work/derived-manifest.json", bytes);
console.log(summary);
