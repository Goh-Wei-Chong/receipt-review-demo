import { readPhoto } from "./photo.js";

const MAX_BYTES = 10 * 1024 * 1024;
const MAX_PIXELS = 25_000_000;
const MAX_EDGE = 2000;
const ASSETS = new URL("./vendor/", import.meta.url);

// Inspect the encoded dimensions before allocating a potentially huge bitmap.
// Browser-provided MIME types and file extensions are only hints.
function dimensions(bytes) {
  const data = new DataView(bytes);
  if (data.byteLength < 24) return null;
  if (
    data.getUint32(0) === 0x89504e47 &&
    data.getUint32(4) === 0x0d0a1a0a &&
    data.getUint32(8) === 13 &&
    data.getUint32(12) === 0x49484452
  ) {
    return [data.getUint32(16), data.getUint32(20)];
  }
  if (data.getUint16(0) !== 0xffd8) return null;

  // JPEG metadata segments may precede the start-of-frame marker.
  let pos = 2;
  while (pos + 4 <= data.byteLength && data.getUint8(pos) === 0xff) {
    while (pos < data.byteLength && data.getUint8(pos) === 0xff) pos++;
    if (pos + 3 > data.byteLength) break;
    const marker = data.getUint8(pos++);
    if (marker === 0xda || marker === 0xd9) break;
    const length = data.getUint16(pos);
    if (length < 2 || pos + length > data.byteLength) break;
    if ([0xc0, 0xc1, 0xc2].includes(marker) && length >= 8) {
      return [data.getUint16(pos + 5), data.getUint16(pos + 3)];
    }
    pos += length;
  }
  return null;
}

export async function prepareImage(blob) {
  if (!(blob instanceof Blob) || !blob.size || blob.size > MAX_BYTES) {
    throw new Error("Choose a JPEG or PNG up to 10 MB.");
  }
  const [width, height] = dimensions(await blob.arrayBuffer()) || [];
  if (!width || !height) throw new Error("Choose a valid JPEG or PNG receipt.");
  if (width * height > MAX_PIXELS || Math.max(width, height) > 16384) {
    throw new Error(
      "Please resize your receipt to 25 megapixels or less, with each side under 16,384 pixels.",
    );
  }

  let bitmap;
  try {
    bitmap = await createImageBitmap(blob, { imageOrientation: "from-image" });
    const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const ctx = canvas.getContext("2d", { alpha: false });
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas;
  } catch {
    throw new Error("The photo could not be read. Try another JPEG or PNG.");
  } finally {
    bitmap?.close();
  }
}

const steps = {
  "loading tesseract core": [0.03, 0.23],
  "initializing tesseract": [0.23, 0.28],
  "loading language traineddata": [0.28, 0.46],
  "initializing api": [0.46, 0.5],
};
const passes = [
  [0.5, 0.8],
  [0.8, 0.94],
  [0.94, 0.99],
];

async function createWorker(errorHandler, logger) {
  const { default: Tesseract } = await import("./vendor/tesseract.esm.min.js");
  const worker = await Tesseract.createWorker("eng", Tesseract.OEM.LSTM_ONLY, {
    workerPath: new URL("worker.js", ASSETS).href,
    workerBlobURL: false,
    corePath: ASSETS.href,
    langPath: ASSETS.href,
    cacheMethod: "none",
    errorHandler,
    logger,
  });
  return { worker, mode: Tesseract.PSM.SINGLE_BLOCK };
}

// One disposable worker per scan. The engine gets the prepared pixels only,
// never a URL or the original file with its embedded metadata.
export async function recognize(canvas, onProgress = () => {}, startWorker = createWorker) {
  if (
    !(canvas instanceof HTMLCanvasElement) ||
    !canvas.width ||
    !canvas.height ||
    Math.max(canvas.width, canvas.height) > MAX_EDGE
  ) {
    throw new Error("Prepare a receipt image before scanning.");
  }
  let worker;
  let timer;
  let finished = false;
  let timedOut = false;
  let lastProgress = 0;
  let pass = -1;
  let best;
  onProgress(0);

  async function scan(errorHandler) {
    const engine = await startWorker(errorHandler, ({ status, progress }) => {
      const step = status === "recognizing text" ? passes[pass] : steps[status];
      if (finished || !step || !Number.isFinite(progress)) return;
      const [start, end] = step;
      lastProgress = Math.max(lastProgress, Math.min(end, start + progress * (end - start)));
      onProgress(lastProgress, pass > 0);
    });
    worker = engine.worker;
    if (finished) return worker.terminate();
    await worker.setParameters({ tessedit_pageseg_mode: engine.mode });
    return readPhoto(
      canvas,
      async (image) => {
        if (finished) throw new Error("Scan ended.");
        pass++;
        const result = await worker.recognize(image);
        return result.data;
      },
      (reading) => {
        best = reading;
      },
    );
  }

  try {
    await new Promise((resolve, reject) => {
      timer = setTimeout(() => {
        timedOut = true;
        reject();
      }, 60_000);
      scan(reject).then(resolve, reject);
    });
  } catch {
    // The original and all optional retries share one deadline. A failed
    // or timed-out retry must never discard a completed reading.
    if (!best) {
      throw new Error(
        timedOut
          ? "Scanning took too long. Try a smaller image or a sample."
          : "Could not scan the receipt. Check your connection and try again.",
      );
    }
  } finally {
    finished = true;
    clearTimeout(timer);
    await worker?.terminate().catch(() => {});
  }
  onProgress(1);
  return best;
}
