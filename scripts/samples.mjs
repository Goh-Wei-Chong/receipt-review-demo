// Produce a fast first view from the same OCR engine used by the "Run OCR" button.
import Tesseract from "tesseract.js";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { extractFields } from "../fields.js";

const worker = await Tesseract.createWorker("eng", Tesseract.OEM.LSTM_ONLY, {
  langPath: fileURLToPath(new URL("../vendor/", import.meta.url)),
  cacheMethod: "none",
});
const samples = [];
try {
  await worker.setParameters({ tessedit_pageseg_mode: Tesseract.PSM.SINGLE_BLOCK });
  for (const n of [1, 2, 3]) {
    const image = "assets/sample-" + n + ".png";
    const bytes = await readFile(new URL("../" + image, import.meta.url));
    const {
      data: { text },
    } = await worker.recognize(bytes);
    console.log(n, text, extractFields(text));
    samples.push({ image, text });
  }
  await writeFile(
    new URL("../samples.js", import.meta.url),
    "// Generated from fictional images with scripts/samples.mjs.\nexport const samples = " +
      JSON.stringify(samples, null, 2) +
      ";\n",
  );
} finally {
  await worker.terminate();
}
