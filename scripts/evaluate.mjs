// Compare both shipped engines on original SROIE scans. Print aggregate metrics
// only. The optional Node canvas implementation is never loaded by the site.
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { createCanvas, loadImage } from "@napi-rs/canvas";
import Tesseract from "tesseract.js";
import { prepareImage } from "../ocr.js";
import { readPhoto } from "../photo.js";
import { createReader } from "../paddle-runtime.js";
import { scanPaddle } from "../paddle.js";
import { extractFields } from "../fields.js";

const [directory, references] = process.argv.slice(2);
if (!directory || !references) throw new Error("Usage: node scripts/evaluate.mjs DATA_DIR TRANSCRIPTS.json");
const labels = (await readFile(join(directory, "labels.jsonl"), "utf8")).trim().split("\n").map(JSON.parse);
const truth = JSON.parse(await readFile(references, "utf8"));
if (!labels.length || new Set(labels.map(({ id }) => id)).size !== labels.length ||
    labels.some(({ id }) => !/^sroie-(train|test)-[a-z0-9]+$/i.test(id) || !truth[id]?.trim())) {
  throw new Error("Expected unique SROIE labels and matching transcripts.");
}

const tokens = (text) => text.normalize("NFKC").toLowerCase().match(/[a-z0-9]+(?:[.,][0-9]+)?/g) || [];
const merchant = (text) => text.toLowerCase().trim().replace(/\s+/g, " ");
function tokenF1(text, reference) {
  const observed = tokens(text);
  const expected = tokens(reference);
  const counts = new Map();
  for (const word of expected) counts.set(word, (counts.get(word) || 0) + 1);
  let overlap = 0;
  for (const word of observed) {
    if (!counts.get(word)) continue;
    counts.set(word, counts.get(word) - 1);
    overlap++;
  }
  return 2 * overlap / (observed.length + expected.length || 1);
}

function score(label, reading) {
  const fields = extractFields(reading.text, reading.firstText);
  const name = merchant(fields.merchant) === merchant(label.merchant_name);
  const date = fields.date === label.transaction_date;
  const total = Boolean(fields.total) && Number(fields.total) === Number(label.total_amount);
  return {
    f1: tokenF1(reading.text, truth[label.id]), name, date, total,
    all: name && date && total, blankDate: !fields.date, blankTotal: !fields.total,
  };
}

function summarize(rows) {
  const count = (key) => rows.filter((row) => row[key]).length;
  return {
    n: rows.length,
    macroTokenF1: Number((100 * rows.reduce((sum, row) => sum + row.f1, 0) / rows.length).toFixed(2)),
    merchant: count("name"), date: count("date"), total: count("total"), all: count("all"),
    blankDates: count("blankDate"), blankTotals: count("blankTotal"),
  };
}

// Adapt the browser's bitmap and worker interfaces to local files and reuse the
// models between images. Keep the app's size checks, resizing and reading order.
globalThis.location = { protocol: "http:" };
globalThis.document = {
  createElement: () => Object.assign(createCanvas(1, 1), { ownerDocument: document }),
};
globalThis.createImageBitmap = async (blob) =>
  Object.assign(await loadImage(Buffer.from(await blob.arrayBuffer())), { close() {} });
const paddle = await createReader(async (url) => new Response(await readFile(new URL(url))));
globalThis.Worker = class {
  async postMessage(image) {
    try {
      this.onmessage({ data: image ? { items: await paddle.read(image) } : { ready: true } });
    } catch {
      this.onerror();
    }
  }
  terminate() {}
};
const tesseract = await Tesseract.createWorker("eng", Tesseract.OEM.LSTM_ONLY, {
  langPath: fileURLToPath(new URL("../vendor/", import.meta.url)),
  cacheMethod: "none",
});
const baseline = [], candidate = [];
try {
  await tesseract.setParameters({ tessedit_pageseg_mode: Tesseract.PSM.SINGLE_BLOCK });
  for (const label of labels) {
    const bytes = await readFile(join(directory, "images", label.id + ".jpg"));
    let canvas;
    try {
      canvas = await prepareImage(new Blob([bytes]));
    } catch (error) {
      if (/resize|10 MB/.test(error.message)) continue;
      throw error;
    }
    const original = await readPhoto(canvas, async (image) =>
      (await tesseract.recognize(image.toBuffer("image/png"))).data);
    const updated = await scanPaddle(canvas, () => {}, performance.now() + 60_000);
    baseline.push(score(label, original));
    candidate.push(score(label, updated));
  }
  if (!baseline.length) throw new Error("No accepted scans.");
  console.log(JSON.stringify({
    excluded: labels.length - baseline.length,
    tesseract: summarize(baseline), paddle: summarize(candidate),
    improved: candidate.filter(({ f1 }, i) => f1 > baseline[i].f1).length,
  }, null, 2));
} finally {
  await tesseract.terminate();
  await paddle.dispose();
}
