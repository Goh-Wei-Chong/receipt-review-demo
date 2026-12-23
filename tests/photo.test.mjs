import assert from "node:assert/strict";
import test from "node:test";
import { assessRead, evenLighting, smoothPrint, textDirection } from "../photo.js";
import { scanTesseract } from "../ocr.js";

function pixels(width, height, gray) {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      data.fill(gray(x, y), i, i + 3);
      data[i + 3] = 255;
    }
  }
  return { data, width, height };
}

function lines(tilt, sideways = false) {
  const slope = Math.tan(tilt * Math.PI / 180);
  const row = (x, y) => (y - Math.round(x * slope) + 50) % 10 < 2 ? 30 : 230;
  return pixels(180, 180, (x, y) => sideways ? row(y, x) : row(x, y));
}

test("projection finds the corrective rotation on both axes and ignores blank pages", () => {
  for (const tilt of [-7, 0, 5]) {
    assert.ok(Math.abs(textDirection(lines(tilt)).angle + tilt) <= 0.5);
  }
  assert.equal(textDirection(lines(0, true)).angle, 90);
  assert.equal(textDirection(pixels(80, 90, () => 200)).angle, 0);
});

test("local contrast evens out a shadow while preserving dark strokes", () => {
  const page = pixels(160, 60, (x, y) => 80 + x - (y === 30 ? 30 : 0));
  evenLighting(page);
  const value = (x, y) => page.data[(y * page.width + x) * 4];
  for (const x of [25, 130]) {
    assert.equal(value(x, 20), 255);
    assert.ok(value(x, 30) < 200);
  }
});

test("smoothing fades isolated specks while keeping broad strokes dark", () => {
  const page = pixels(32, 32, (x, y) => (x === 8 && y === 8) || (x > 18 && x < 24) ? 0 : 255);
  smoothPrint(page);
  const value = (x, y) => page.data[(y * page.width + x) * 4];
  assert.ok(value(8, 8) > 200);
  assert.equal(value(21, 15), 0);
  assert.equal(value(12, 12), 255);
});

const clean = { text: "FICTIONAL CAFE\nTEA 4.00\nTOTAL SGD 4.00", confidence: 86 };
const weak = { text: "CAFE\nTOTA1 4.00", confidence: 42 };

test("a lone confident token or punctuation cannot outrank a coherent receipt", () => {
  for (const text of ["", "word", "...| --@$"]) {
    const result = assessRead({ text, confidence: 100 });
    assert.ok(result.weak);
    assert.ok(result.score < assessRead(clean).score);
  }
});

// Stand in for the browser's drawing surface. Only the temporary canvases
// can be drawn on, so an attempt to change the original fails the test.
class Preview {
  constructor(image) {
    this.width = image.width;
    this.height = image.height;
    this.ownerDocument = {
      createElement: () => ({
        getContext: () => ({
          fillRect() {},
          translate() {},
          rotate() {},
          drawImage() {},
          getImageData: () => structuredClone(image),
          putImageData() {},
        }),
      }),
    };
  }
}

async function scan(image, ...readings) {
  const progress = [];
  let terminated = false;
  const preview = new Preview(image);
  const engine = async (_, logger) => ({
    mode: 6,
    worker: {
      async setParameters() {},
      async recognize(canvas) {
        logger({ status: "recognizing text", progress: 1 });
        assert.ok(Math.max(canvas.width, canvas.height) <= 180);
        const reading = readings.shift();
        return { data: typeof reading === "function" ? await reading() : reading };
      },
      async terminate() { terminated = true; },
    },
  });
  const result = await scanTesseract(preview, (value) => progress.push(value), 60_000, engine);
  assert.ok(terminated);
  assert.equal(readings.length, 0);
  assert.deepEqual(progress, progress.toSorted((a, b) => a - b));
  assert.equal(progress.at(-1), 1);
  return result;
}

test("clean reads skip retries, weak or tilted reads can be replaced as a whole", async () => {
  globalThis.HTMLCanvasElement = Preview;
  const original = await scan(lines(0), clean);
  assert.equal(original.enhanced, false);
  const faint = pixels(180, 180, (_, y) => y % 10 < 2 ? 200 : 230);
  assert.ok(textDirection(faint).faint);
  assert.equal((await scan(faint, clean, weak)).text, clean.text);
  for (const image of [lines(0), lines(5)]) {
    const result = await scan(image, weak, clean);
    assert.equal(result.enhanced, true);
    assert.equal(result.text, clean.text);
    assert.equal(result.firstText, weak.text);
  }
  const worse = await scan(lines(5), clean, weak);
  assert.equal(worse.text, clean.text);
});

test("sideways pages try the opposite direction only after a weak correction", async () => {
  globalThis.HTMLCanvasElement = Preview;
  const sideways = lines(0, true);
  assert.equal((await scan(sideways, weak, clean)).text, clean.text);
  assert.equal((await scan(sideways, weak, weak, clean)).text, clean.text);
});

test("a failed retry or a shared deadline returns the completed first read", async (t) => {
  globalThis.HTMLCanvasElement = Preview;
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fail = () => { throw new Error("retry error"); };
  const stall = () => {
    t.mock.timers.tick(60_000);
    return new Promise(() => {});
  };
  assert.equal((await scan(lines(0), weak, fail)).text, weak.text);
  assert.equal((await scan(lines(0), weak, stall)).text, weak.text);
  await assert.rejects(scan(lines(0), stall), /took too long/);
});
