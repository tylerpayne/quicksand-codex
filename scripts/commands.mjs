// Time both uvx process startup to first stdout and full invocation to exit.
// Alternate order to limit drift between configurations. One VM at a time.
import { spawn, execFileSync } from "node:child_process";
import { once } from "node:events";
import {
  readFileSync,
  writeFileSync,
  appendFileSync,
  openSync,
  closeSync,
} from "node:fs";
import { resolve } from "node:path";

const ref = readFileSync(".work/reference", "utf8").trim();
if (!process.env.RUN_DIR) throw Error("Use ./measure.zsh");
const output = resolve(process.env.RUN_DIR, "commands.csv");
writeFileSync(
  output,
  "pair,image,network,entrypoint,stdout_ms,total_ms,exit,python\n",
);
const modes = [];
for (const network of ["off"]) {
  for (const image of ["slim", "codex"])
    modes.push({ network, image, setup: false });
}
modes.push({ network: "off", image: "codex", setup: true });
for (let pair = 1; pair <= 10; pair++) {
  for (const { network, image, setup } of pair % 2
    ? modes
    : [...modes].reverse()) {
    const args = ["quick-sandbox@0.17.0", "run"];
    if (network === "off") args.push("--no-network");
    args.push(image === "slim" ? "python:3.12-slim" : ref);
    if (setup) args.push("/opt/entrypoint.sh", "-c", "python -");
    else args.push("python", "-");
    const env = {
      ...process.env,
      QUICKSAND_HOME: resolve(
        ".work",
        image === "slim" ? "comparison" : "home",
      ),
    };
    const fd = openSync("scripts/probe.py", "r");
    const start = performance.now();
    const child = spawn("uvx", args, {
      env,
      stdio: [fd, "pipe", "inherit"],
      timeout: 30000,
    });
    const done = once(child, "close");
    closeSync(fd);
    let data = "",
      first;
    child.stdout.on("data", (part) => {
      data += part.toString();
      if (data.includes("Python 3.")) first ??= performance.now() - start;
    });
    const [status] = await done;
    const elapsed = performance.now() - start;
    const version = data.match(/Python ([\d.]+) on Linux/)?.[1];
    if (
      status !== 0 ||
      !version ||
      !first ||
      !data.includes("Network interfaces lo") ||
      (network === "off" && data.includes("eth0")) ||
      !data.includes("directory? False")
    )
      throw Error("Failed probe in " + image + " " + data);
    const row = [
      pair,
      image,
      network,
      setup ? "login" : "direct",
      first.toFixed(2),
      elapsed.toFixed(2),
      status,
      version,
    ].join(",");
    console.log(row);
    appendFileSync(output, row + "\n");
    execFileSync("zsh", ["scripts/verify-stop.zsh"], { timeout: 5000 });
  }
}
