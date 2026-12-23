import { inspectPhoto, enhancedCopy, assessRead } from "./photo.js";

function pageSlope(items) {
  // Perspective can leave the amounts one row above their labels, even
  // after rotation. Estimate the remaining tilt from long text boxes.
  const slopes = [];
  for (const { poly: [a, b, c, d] } of items) {
    const width = b[0] - a[0] + c[0] - d[0];
    const height = d[1] - a[1] + c[1] - b[1];
    if (width <= Math.max(2, 2 * height)) continue;
    const slope = (b[1] - a[1] + c[1] - d[1]) / width;
    if (Math.abs(slope) <= 0.3) slopes.push(slope);
  }
  if (slopes.length < 5) return 0;
  slopes.sort((a, b) => a - b);
  const mid = Math.floor(slopes.length / 2);
  const slope = (slopes[mid] + slopes[Math.floor((slopes.length - 1) / 2)]) / 2;
  return Math.abs(slope) >= 0.025 ? slope : 0;
}

// The detector often returns separate boxes for a label and its amount.
// Reunite boxes on the same baseline before passing the text to the parser.
export function readBoxes(items) {
  const slope = pageSlope(items);
  const boxes = items.filter(({ text }) => text.trim()).map(({ text, poly, score }) => {
    const ys = poly.map(([x, y]) => y - x * slope);
    return {
      left: Math.min(...poly.map((point) => point[0])),
      center: (Math.max(...ys) + Math.min(...ys)) / 2,
      height: Math.max(1, Math.max(...ys) - Math.min(...ys)),
      text: text.trim(),
      score,
    };
  });
  const rows = [];
  let confidenceSum = 0;
  for (const box of boxes.sort((a, b) => a.center - b.center)) {
    confidenceSum += box.score;
    const row = rows.at(-1);
    if (row && box.center - row[0].center < 0.5 * Math.min(box.height, row[0].height)) {
      row.push(box);
    } else {
      rows.push([box]);
    }
  }
  const text = rows.map((row) =>
    row.sort((a, b) => a.left - b.left).map((box) => box.text).join(" "),
  ).join("\n");
  const confidence = Math.round(100 * confidenceSum / Math.max(1, boxes.length));
  const reading = assessRead({ text, confidence });
  return { ...reading, confidence, weak: reading.weak || confidence < 85 };
}

function request(worker, image, milliseconds) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(reject, milliseconds);
    worker.onerror = worker.onmessageerror = () => {
      clearTimeout(timer);
      reject();
    };
    worker.onmessage = ({ data }) => {
      clearTimeout(timer);
      if (data.failed) reject();
      else resolve(data);
    };
    worker.postMessage(image, image ? [image.data.buffer] : []);
  });
}

export async function scanPaddle(canvas, onProgress, deadline) {
  const worker = new Worker(new URL("./paddle-worker.js", import.meta.url), { type: "module" });
  const remaining = () => Math.max(0, deadline - performance.now());

  async function read(angle, adjust = false, faint = false) {
    const image = angle || adjust ? enhancedCopy(canvas, { angle, faint }) : canvas;
    try {
      const pixels = image.getContext("2d").getImageData(0, 0, image.width, image.height);
      const { items } = await request(worker, pixels, remaining());
      return readBoxes(items);
    } finally {
      if (image !== canvas) image.width = image.height = 0;
    }
  }

  let best;
  try {
    onProgress(0.05, false, "Loading PaddleOCR");
    // Reserve time for the local fallback if the larger assets fail to load.
    await request(worker, null, Math.min(40_000, remaining()));
    onProgress(0.5, false, "Reading with PaddleOCR");
    const { angle, faint } = inspectPhoto(canvas);
    const first = await read(angle);
    best = { ...first, enhanced: Boolean(angle) };
    const sideways = Math.abs(angle) > 45;
    if (first.weak || first.confidence < 90) {
      onProgress(0.8, true, "Checking another scan");
      const retry = sideways ? await read(angle - 180) : await read(0, true, faint);
      if (retry.score > best.score + 2) {
        best = { ...retry, enhanced: true, firstText: first.text };
      }
    }
  } catch {
    // A retry may fail after the first pass produced a complete reading.
    if (!best) throw new Error("PaddleOCR unavailable.");
  } finally {
    worker.terminate();
  }
  if (!best.text.trim()) throw new Error("PaddleOCR returned no text.");
  onProgress(1);
  return { ...best, engine: "PaddleOCR v6" };
}
