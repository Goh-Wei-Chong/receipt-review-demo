// Regenerate the static OCR runtime with npm ci --ignore-scripts && npm run vendor.
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { basename } from "node:path";

const modules = new URL("../node_modules/", import.meta.url);
const vendor = new URL("../vendor/", import.meta.url);
await mkdir(vendor, { recursive: true });

// createWorker selects one of these three cores based on WebAssembly support.
// This demo always selects the LSTM engine and does not load the legacy models.
const assets = [
  "tesseract.js/dist/tesseract.esm.min.js",
  "tesseract.js/dist/tesseract.min.js.LICENSE.txt",
  "tesseract.js/dist/worker.min.js",
  "tesseract.js/dist/worker.min.js.LICENSE.txt",
  "tesseract.js-core/tesseract-core-lstm.wasm.js",
  "tesseract.js-core/tesseract-core-simd-lstm.wasm.js",
  "tesseract.js-core/tesseract-core-relaxedsimd-lstm.wasm.js",
  "@tesseract.js-data/eng/4.0.0_best_int/eng.traineddata.gz",
];
await Promise.all(
  assets.map((asset) => copyFile(new URL(asset, modules), new URL(basename(asset), vendor))),
);

// A failed language load can leave createWorker pending before the caller gets
// a handle to terminate it. Give even an uninitialized worker a finite lifetime.
await writeFile(
  new URL("worker.js", vendor),
  "setTimeout(() => self.close(), 65000);\nimportScripts('./worker.min.js');\n",
);

const notices = [
  "Tesseract.js and Tesseract.js-core — https://github.com/naptha/tesseract.js",
  "English model — https://github.com/naptha/tessdata/tree/gh-pages/4.0.0_best_int (Apache-2.0)",
  "Packaged by @tesseract.js-data/eng — https://www.npmjs.com/package/@tesseract.js-data/eng (MIT)",
  "Copyright Balearica and contributors. MIT terms below.",
];
for (const source of [
  "tesseract.js/LICENSE.md",
  "tesseract.js-core/LICENSE",
  "idb-keyval/LICENCE",
  "wasm-feature-detect/LICENSE",
  "is-url/LICENSE-MIT",
  "zlibjs/LICENSE",
  "regenerator-runtime/LICENSE",
]) {
  const license = await readFile(new URL(source, modules), "utf8");
  notices.push("\n" + source + "\n" + license.trim());
}
await writeFile(new URL("LICENSES.txt", vendor), notices.join("\n") + "\n");
