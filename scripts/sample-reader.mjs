import { PNG } from "pngjs";
import { readFile } from "node:fs/promises";
import { createReader } from "../paddle-runtime.js";
import { readBoxes } from "../paddle.js";

export async function scanSamples() {
  // PaddleOCR.js checks for an HTTP page. In Node, read only the vendored
  // model files and the fictional PNGs from disk. No network is needed.
  globalThis.location = { protocol: "http:" };
  const reader = await createReader(async (url) => new Response(await readFile(new URL(url))));
  const samples = [];
  try {
    for (const n of [1, 2, 3]) {
      const image = "assets/sample-" + n + ".png";
      const bytes = await readFile(new URL("../" + image, import.meta.url));
      const { text } = readBoxes(await reader.read(PNG.sync.read(bytes)));
      samples.push({ image, text });
    }
  } finally {
    await reader.dispose();
  }
  return samples;
}
