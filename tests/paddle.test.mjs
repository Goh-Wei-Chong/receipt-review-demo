import assert from "node:assert/strict";
import test from "node:test";
import { samples } from "../samples.js";
import { scanSamples } from "../scripts/sample-reader.mjs";
import { readBoxes, scanPaddle } from "../paddle.js";
import { recognize } from "../ocr.js";

function box(text, x, y, score = 0.98) {
  return {
    text,
    score,
    poly: [[x, y], [x + 40, y], [x + 40, y + 12], [x, y + 12]],
  };
}

test("the bundled PaddleOCR detector and recognizer reproduce the fictional previews offline", async () => {
  const actual = await scanSamples();
  assert.deepEqual(actual, samples);
});

test("reassembles split amounts and labels left-to-right without joining adjacent rows", () => {
  const read = readBoxes([
    box("12.50", 130, 2), box("SGD", 70, 1), box("TOTAL", 0, 3),
    box("CHANGE", 0, 17), box("0.50", 130, 15),
  ]);
  assert.equal(read.text, "TOTAL SGD 12.50\nCHANGE 0.50");
  assert.equal(read.weak, false);
  assert.equal(readBoxes([]).weak, true);
});

test("uses sloping text boxes to keep distant columns together", () => {
  const boxes = [0, 20, 40].flatMap((y) => [0, 200].map((x) => {
    const item = box(String(x + y), x, y);
    item.poly = item.poly.map(([col, row]) => [col, row - col / 10]);
    return item;
  }));
  assert.equal(readBoxes(boxes.reverse()).text, "0 200\n20 220\n40 240");
});

test("the primary worker terminates after a failed retry and keeps the readable first pass", async () => {
  let terminated = false;
  let count = 0;
  globalThis.Worker = class {
    postMessage(message) {
      if (message === null) this.onmessage({ data: { ready: true } });
      else if (count++ === 0) this.onmessage({ data: { items: [box("STORE", 0, 0)] } });
      else this.onmessage({ data: { failed: true } });
    }
    terminate() { terminated = true; }
  };
  const context = {
    fillRect() {}, translate() {}, rotate() {}, drawImage() {}, putImageData() {},
    getImageData: () => ({ width: 4, height: 4, data: new Uint8ClampedArray(64) }),
  };
  const canvas = {
    width: 4,
    height: 4,
    getContext: () => context,
    ownerDocument: { createElement: () => ({ getContext: () => context }) },
  };
  const result = await scanPaddle(canvas, () => {}, performance.now() + 60_000);
  assert.equal(result.text, "STORE");
  assert.equal(result.engine, "PaddleOCR v6");
  assert.ok(terminated);
  assert.equal(count, 2);
});

test("the local fallback runs only after a primary failure and inherits the remaining budget", async () => {
  globalThis.HTMLCanvasElement = class { width = 10; height = 10; };
  const image = new HTMLCanvasElement();
  let attempts = 0;
  const fallback = async (input, progress, timeLeft) => {
    attempts++;
    assert.equal(input, image);
    assert.ok(timeLeft > 0 && timeLeft <= 60_000);
    return { text: "local fallback" };
  };
  const success = async () => ({ text: "primary" });
  const failure = async () => { throw new Error("unavailable"); };
  assert.equal((await recognize(image, undefined, success, fallback)).text, "primary");
  assert.equal(attempts, 0);
  const result = await recognize(image, undefined, failure, fallback);
  assert.equal(result.text, "local fallback");
  assert.equal(result.engine, "Tesseract");
  assert.equal(attempts, 1);
  image.width = 2001;
  await assert.rejects(recognize(image, undefined, success, fallback), /Prepare/);
});
