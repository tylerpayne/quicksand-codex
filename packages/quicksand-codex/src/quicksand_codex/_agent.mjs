// Runs inside a fresh, network-disabled Linux VM. Each JSON line on stdout is
// either an unsigned Responses request for the relay or a final answer.
import { readFileSync } from "node:fs";
import { arch, release, platform } from "node:os";
import { createInterface } from "node:readline";

const lines = createInterface({ input: process.stdin, terminal: false });
const input = lines[Symbol.asyncIterator]();

async function receive() {
  const { done, value } = await input.next();
  if (done) throw new Error("Relay closed before the response arrived");
  return JSON.parse(value);
}

function emit(value) {
  process.stdout.write(JSON.stringify(value) + "\n");
}

const tool = {
  type: "function",
  name: "get_runtime",
  description: "Read the operating system, kernel release, architecture and Node.js version inside this Linux VM.",
  parameters: { type: "object", properties: {}, required: [], additionalProperties: false },
  strict: true,
};

async function run() {
  const { prompt, model } = await receive();
  const boot_id = readFileSync("/proc/sys/kernel/random/boot_id", "utf8").trim();
  const history = [{ role: "user", content: prompt }];

  for (let turn = 0; turn < 2; turn++) {
    const body = {
      model,
      input: history,
      store: false,
      reasoning: { effort: "none" },
      parallel_tool_calls: false,
      max_output_tokens: 256,
      tools: [tool],
      tool_choice: turn === 0 ? "auto" : "none",
    };
    emit({ boot_id, body });
    const { output } = await receive();
    const calls = output.filter((item) => item.type === "function_call");
    if (!calls.length) {
      const parts = output.filter((item) => item.type === "message")
        .flatMap((item) => item.content);
      if (parts.some((part) => part.type === "refusal")) throw new Error("Model refused");
      const text = parts.filter((part) => part.type === "output_text")
        .map((part) => part.text).join("");
      if (!text.trim()) throw new Error("Missing answer");
      emit({ text, tool_calls: turn });
      return;
    }
    if (turn !== 0 || calls.length !== 1 || calls[0].name !== tool.name)
      throw new Error("Unexpected tool call");
    const args = JSON.parse(calls[0].arguments);
    if (JSON.stringify(args) !== "{}") throw new Error("Unexpected tool arguments");

    const runtime = { os: platform(), kernel: release(), arch: arch(), node: process.version };
    history.push(...output, {
      type: "function_call_output",
      call_id: calls[0].call_id,
      output: JSON.stringify(runtime),
    });
  }
}

try {
  await run();
} catch (error) {
  // Keep prompts, credentials and raw responses out of diagnostics.
  process.stderr.write("Agent protocol failed\n");
  process.exitCode = 1;
} finally {
  lines.close();
  process.stdin.unref?.();
}
