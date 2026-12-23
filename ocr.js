import { readPhoto } from "./photo.js";
import { scanPaddle } from "./paddle.js";

const MAX_BYTES = 10 * 1024 * 1024;
const MAX_PIXELS = 25_000_000;
const MAX_EDGE = 2000;
const ASSETS = new URL("./vendor/", import.meta.url);

// A static WebP can be lossy (VP8), lossless (VP8L), or wrapped in VP8X
// with optional metadata. Verify the actual frame as well as the canvas.
// https://developers.google.com/speed/webp/docs/riff_container
function webpDimensions(data) {
  if (data.getUint32(4, true) + 8 !== data.byteLength) return null;
  const uint24 = (at) => data.getUint16(at, true) + data.getUint8(at + 2) * 65536;
  let canvas;
  let frame;
  for (let pos = 12; pos < data.byteLength;) {
    if (pos + 8 > data.byteLength) return null;
    const type = String.fromCharCode(...new Uint8Array(data.buffer, pos, 4));
    const size = data.getUint32(pos + 4, true);
    const start = pos + 8;
    const end = start + size;
    if (end > data.byteLength || (size % 2 && (end === data.byteLength || data.getUint8(end)))) {
      return null;
    }
    if (type === "ANIM" || type === "ANMF" ||
        (type === "VP8X" && size && (data.getUint8(start) & 2))) {
      throw new Error("Animated WebP is unsupported. Choose a still image.");
    }
    if (type === "VP8X") {
      if (pos !== 12 || size !== 10) return null;
      canvas = [uint24(start + 4) + 1, uint24(start + 7) + 1];
    } else if (type === "VP8 ") {
      if (frame || size < 10 || (data.getUint8(start) & 1) || uint24(start + 3) !== 0x2a019d) {
        return null;
      }
      frame = [data.getUint16(start + 6, true) & 0x3fff, data.getUint16(start + 8, true) & 0x3fff];
    } else if (type === "VP8L") {
      if (frame || size < 5 || data.getUint8(start) !== 0x2f) return null;
      const bits = data.getUint32(start + 1, true);
      if (bits >>> 29) return null;
      frame = [(bits & 0x3fff) + 1, ((bits >>> 14) & 0x3fff) + 1];
    } else if (pos === 12) {
      return null;
    }
    pos = end + size % 2;
  }
  if (!frame || (canvas && (canvas[0] !== frame[0] || canvas[1] !== frame[1]))) return null;
  return frame;
}

// Inspect the encoded dimensions before allocating a potentially huge bitmap.
// Browser-provided MIME types and file extensions are only hints.
function dimensions(bytes) {
  const data = new DataView(bytes);
  if (data.byteLength < 24) return null;
  if (data.getUint32(0) === 0x52494646 && data.getUint32(8) === 0x57454250) {
    return webpDimensions(data);
  }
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
    throw new Error("Choose a JPEG, PNG or still WebP up to 10 MB.");
  }
  const [width, height] = dimensions(await blob.arrayBuffer()) || [];
  if (!width || !height) throw new Error("Choose a valid JPEG, PNG or still WebP receipt.");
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
    throw new Error("The photo could not be read. Try another JPEG, PNG or still WebP.");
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

// Both local engines share one deadline. Neither receives the original file,
// any embedded metadata or a URL pointing to the user's receipt.
export async function recognize(
  canvas,
  onProgress = () => {},
  primary = scanPaddle,
  fallback = scanTesseract,
) {
  if (
    !(canvas instanceof HTMLCanvasElement) ||
    !canvas.width ||
    !canvas.height ||
    Math.max(canvas.width, canvas.height) > MAX_EDGE
  ) {
    throw new Error("Prepare a receipt image before scanning.");
  }
  const deadline = performance.now() + 60_000;
  try {
    return await primary(canvas, onProgress, deadline);
  } catch {
    const remaining = deadline - performance.now();
    if (remaining <= 0) throw new Error("Scanning took too long. Try a smaller image or a sample.");
    const progress = (fraction, retrying) => onProgress(fraction, retrying, "Trying Tesseract");
    const result = await fallback(canvas, progress, remaining);
    return { ...result, engine: "Tesseract" };
  }
}

export async function scanTesseract(canvas, onProgress, timeout, startWorker = createWorker) {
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
      }, timeout);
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
