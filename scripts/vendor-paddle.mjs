// Build the same-origin browser SDK and verify the official ONNX archives.
// An ordinary rebuild uses the checked-in weights without network access.
import { build } from "esbuild-wasm";
import { createHash } from "node:crypto";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const vendor = new URL("../vendor/paddle/", import.meta.url);
const modules = new URL("../node_modules/", import.meta.url);
await mkdir(vendor, { recursive: true });

const modelBase =
  "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/";
const models = {
  "PP-OCRv6_small_det": "d218f6fbf0f1c23d2161bd6ac7f5eaa6104fa89955c09290497e31008e2618e4",
  "PP-OCRv6_small_rec": "d267ab077a44a0eedb1ea8f8c542d263f211de8e9d7a029bf9fcfff7e5a88fb1",
};
const sha256 = (data) => createHash("sha256").update(data).digest("hex");
for (const [name, digest] of Object.entries(models)) {
  const destination = new URL(name + ".tar", vendor);
  const local = await readFile(destination).catch((error) => {
    if (error.code !== "ENOENT") throw error;
  });
  let data = local;
  if (!local) {
    const response = await fetch(modelBase + name + "_onnx_infer.tar", {
      signal: AbortSignal.timeout(90_000),
    });
    if (!response.ok) throw new Error("Could not fetch " + name + ": HTTP " + response.status);
    data = Buffer.from(await response.arrayBuffer());
  }
  if (sha256(data) !== digest) throw new Error("Unexpected SHA-256 for " + name);
  if (!local) await writeFile(destination, data);
}

// The application runs the SDK in its own module worker. It only needs the
// WASM execution provider, with the matching runtime files beside the bundle.
await build({
  absWorkingDir: root,
  stdin: {
    contents: [
      'export { PaddleOCR } from "@paddleocr/paddleocr-js";',
      'export { default as cv } from "@techstark/opencv-js";',
    ].join("\n"),
    resolveDir: root,
  },
  alias: { "onnxruntime-web": "onnxruntime-web/wasm" },
  conditions: ["onnxruntime-web-use-extern-wasm"],
  // OpenCV includes Node-only code paths in its universal distribution.
  define: { process: "undefined" },
  external: ["fs", "path", "crypto"],
  platform: "browser",
  format: "esm",
  bundle: true,
  minify: true,
  legalComments: "inline",
  outfile: fileURLToPath(new URL("sdk.js", vendor)),
});
const runtime = ["ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"];
for (const name of runtime) {
  await copyFile(new URL("onnxruntime-web/dist/" + name, modules), new URL(name, vendor));
}

const sums = Object.entries(models).map(([name, hash]) => hash + "  " + name + ".tar");
for (const name of ["sdk.js", ...runtime]) {
  sums.push(sha256(await readFile(new URL(name, vendor))) + "  " + name);
}
await writeFile(new URL("SHA256SUMS", vendor), sums.join("\n") + "\n");
