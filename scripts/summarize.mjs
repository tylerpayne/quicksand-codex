// Recompute the medians from raw samples. No virtual machines or network needed.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { deepStrictEqual } from "node:assert";

const dir = process.argv[2] ?? "results";
const groups = new Map();
const ids = new Set();
const trials = new Set();
function rows(file) {
  const [header, ...lines] = readFileSync(join(dir, file + ".csv"), "utf8")
    .trim()
    .split(/\r?\n/);
  const keys = header.split(",");
  return lines.map((line) => {
    const values = line.split(",");
    if (values.length !== keys.length) throw Error("Malformed row in " + file);
    return Object.fromEntries(keys.map((k, i) => [k, values[i]]));
  });
}
function checkTrial(group, row) {
  const key = group + "/" + row.pair;
  if (row.network !== "off" || !/^(?:[1-9]|10)$/.test(row.pair) || trials.has(key))
    throw Error("Invalid or duplicate trial " + key);
  trials.add(key);
}
function add(key, value) {
  if (!groups.has(key)) groups.set(key, []);
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) throw Error("Invalid measurement " + key);
  groups.get(key).push(n);
}
for (const image of ["slim", "codex"]) {
  for (const r of rows(image)) {
    checkTrial(image, r);
    if (ids.has(r.boot_id) || r.hvf !== "True" || !r.boot_id ||
        Number(r.python_ready_ms) < Number(r.start_ms))
      throw Error("Invalid boot record " + r.boot_id);
    ids.add(r.boot_id);
    for (const metric of ["start_ms", "python_ready_ms", "stop_ms"])
      add([image, r.network, metric].join("/"), r[metric]);
  }
}
for (const r of rows("commands")) {
  const mode = r.image + "/" + r.entrypoint;
  if (!["slim/direct", "codex/direct", "codex/login"].includes(mode) ||
      r.exit !== "0" || Number(r.stdout_ms) > Number(r.total_ms))
    throw Error("Invalid CLI invocation");
  checkTrial(mode, r);
  for (const metric of ["stdout_ms", "total_ms"])
    add([r.image, r.network, r.entrypoint, metric].join("/"), r[metric]);
}
const summary = {};
for (const [key, values] of groups) {
  values.sort((x, y) => x - y);
  const n = values.length;
  if (n !== 10) throw Error("Incomplete series " + key);
  const mid = (values[4] + values[5]) / 2;
  summary[key] = {
    n,
    median: +mid.toFixed(2),
    min: +values[0].toFixed(2),
    max: +values[9].toFixed(2),
  };
}
if (groups.size !== 12 || trials.size !== 50) throw Error("Missing test cases");
const report = join(dir, "timings.json");
if (process.argv[3] === "--write" && dir !== "results") {
  writeFileSync(report, JSON.stringify(summary, null, 2) + "\n");
} else {
  deepStrictEqual(summary, JSON.parse(readFileSync(report, "utf8")));
}
console.table(summary);
