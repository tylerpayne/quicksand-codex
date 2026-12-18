// Inspect layer tar headers via libarchive. Nothing is extracted on the host.
import { execFileSync } from "node:child_process";
import { existsSync, writeFileSync, readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
export const read = (name) => JSON.parse(readFileSync(name, "utf8"));
export const manifest = read("codex-universal-arm64.json");
export const source = (id) => ".work/source/" + id + ".gz";
export function scan(file) {
  const table = execFileSync("bsdtar", ["-tvf", file], {
    encoding: "utf8",
    maxBuffer: 128 * 1024 ** 2,
    env: { ...process.env, LC_ALL: "C" },
  })
    .trimEnd()
    .split("\n");
  let bytes = 0,
    entries = 0;
  const totals = {};
  for (const line of table) {
    const fields = line.trim().split(/\s+/, 9);
    if (!fields[8] || !Number.isSafeInteger(+fields[4])) throw Error(line);
    entries++;
    if (line[0] !== "-") continue;
    const size = Number(fields[4]);
    bytes += size;
    const path = fields[8].replace(/^\.\//, "");
    const key =
      path.match(
        /^root\/(?:\.pyenv\/versions|\.nvm\/versions\/node|\.rustup\/toolchains|\.local\/share\/mise\/installs\/[^/]+|\.phpenv\/versions|\.local\/share\/swiftly\/toolchains|\.swiftly\/toolchains)\/[^/]+/,
      )?.[0] ?? path.split("/").slice(0, 2).join("/");
    totals[key] = (totals[key] ?? 0) + size;
  }
  return {
    entries,
    bytes,
    groups: Object.fromEntries(
      Object.entries(totals)
        .filter(([, n]) => n >= 1000000)
        .sort((a, b) => b[1] - a[1]),
    ),
  };
}
if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  const data = existsSync(".work/source-sizes.json")
    ? read(".work/source-sizes.json")
    : {};
  for (const id of manifest.layers.keys()) {
    if (!existsSync(source(id)) || data[id]) continue;
    data[id] = scan(source(id));
    console.log(
      id,
      data[id].bytes,
      data[id].entries,
      Object.keys(data[id].groups).slice(0, 15).join(" "),
    );
    writeFileSync(
      ".work/source-sizes.json",
      JSON.stringify(data, null, 2) + "\n",
    );
  }
}
