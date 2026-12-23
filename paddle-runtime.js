// Loaded only inside our disposable worker, or by the offline sample tests.
import { PaddleOCR, cv } from "./vendor/paddle/sdk.js";

const assets = new URL("./vendor/paddle/", import.meta.url);
const detector = "PP-OCRv6_small_det";
const recognizer = "PP-OCRv6_small_rec";
const detectorUrl = new URL(detector + ".tar", assets).href;
const recognizerUrl = new URL(recognizer + ".tar", assets).href;

export async function createReader(load = fetch) {
  const model = await PaddleOCR.create({
    textDetectionModelName: detector,
    textDetectionModelAsset: { url: detectorUrl },
    textRecognitionModelName: recognizer,
    textRecognitionModelAsset: { url: recognizerUrl },
    // Avoid the SDK's default remote model and worker URLs.
    worker: false,
    ortOptions: { backend: "wasm", numThreads: 1, wasmPaths: assets.href },
    fetch(url) {
      if (url !== detectorUrl && url !== recognizerUrl) throw new Error("Unexpected model URL.");
      return load(url, { mode: "same-origin", redirect: "error", credentials: "omit" });
    },
  });
  return {
    async read(pixels) {
      const source = cv.matFromImageData(pixels);
      try {
        const [result] = await model.predict(source, {
          textDetLimitType: "max",
          textDetLimitSideLen: 960,
        });
        return result.items;
      } finally {
        source.delete();
      }
    },
    dispose: () => model.dispose(),
  };
}
