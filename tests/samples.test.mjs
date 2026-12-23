import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import test from "node:test";
import Tesseract from "tesseract.js";
import { extractFields } from "../fields.js";
import { samples } from "../samples.js";

test("the bundled English model reads the three sample images into reviewable fields", async () => {
  const expected = [
    ["DEMO CAFE", "2026-12-04", "12.50"],
    ["PAPER & PINE", "2026-03-16", "28.40"],
    ["DAWN BAKERY", "2026-01-28", "9.80"],
  ];
  const worker = await Tesseract.createWorker("eng", Tesseract.OEM.LSTM_ONLY, {
    langPath: fileURLToPath(new URL("../vendor/", import.meta.url)),
    cacheMethod: "none",
  });
  try {
    await worker.setParameters({ tessedit_pageseg_mode: Tesseract.PSM.SINGLE_BLOCK });
    for (const [i, [merchant, date, total]] of expected.entries()) {
      const image = await readFile(new URL("../" + samples[i].image, import.meta.url));
      const {
        data: { text },
      } = await worker.recognize(image);
      const fields = { merchant, date, currency: "SGD", total };
      assert.deepEqual(extractFields(text), fields);
      assert.deepEqual(extractFields(samples[i].text), fields);
    }
  } finally {
    await worker.terminate();
  }
});
