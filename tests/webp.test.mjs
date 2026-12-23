import assert from "node:assert/strict";
import test from "node:test";
import { prepareImage } from "../ocr.js";

// Container headers exercise the pre-decode checks, independent of browser codecs.
function chunk(type, bytes) {
  const header = Buffer.alloc(8);
  header.write(type);
  header.writeUInt32LE(bytes.length, 4);
  return Buffer.concat([header, bytes, Buffer.alloc(bytes.length % 2)]);
}

function webp(...parts) {
  const header = Buffer.from("RIFF0000WEBP");
  header.writeUInt32LE(parts.reduce((sum, part) => sum + part.length, 4), 4);
  return new Blob([header, ...parts], { type: "image/jpeg" });
}

function lossless(width, height) {
  const bytes = Buffer.alloc(5);
  bytes[0] = 0x2f;
  bytes.writeUInt32LE((width - 1) + (height - 1) * 16384, 1);
  return chunk("VP8L", bytes);
}

function extended(flags) {
  const bytes = Buffer.alloc(10);
  bytes[0] = flags;
  bytes.writeUIntLE(799, 4, 3);
  bytes.writeUIntLE(1199, 7, 3);
  return chunk("VP8X", bytes);
}

const frame = lossless(800, 1200);
const lossy = chunk("VP8 ", Buffer.from([0, 0, 0, 0x9d, 1, 0x2a, 32, 3, 176, 4]));

test("static lossy, lossless and extended WebP headers reach the browser decoder", async () => {
  let closed = 0;
  globalThis.createImageBitmap = async () => ({
    width: 800, height: 1200, close() { closed++; },
  });
  globalThis.document = {
    createElement: () => ({ getContext: () => ({ fillRect() {}, drawImage() {} }) }),
  };
  for (const image of [webp(lossy), webp(frame), webp(extended(8), frame, chunk("EXIF", Buffer.alloc(3)))]) {
    const result = await prepareImage(image);
    assert.equal(result.width, 800);
    assert.equal(result.height, 1200);
  }
  assert.equal(closed, 3);
});

test("rejects animated, mismatched, oversized and truncated WebP before allocating a bitmap", async () => {
  let decoded = false;
  globalThis.createImageBitmap = async () => { decoded = true; };
  await assert.rejects(prepareImage(webp(extended(2), frame)), /Animated/);
  for (const type of ["ANIM", "ANMF"]) {
    await assert.rejects(prepareImage(webp(extended(0), frame, chunk(type, Buffer.alloc(6)))), /Animated/);
  }
  await assert.rejects(prepareImage(webp(lossless(6000, 6000))), /25 megapixels/);
  await assert.rejects(prepareImage(webp(extended(0), lossless(6000, 6000))), /valid/);
  await assert.rejects(prepareImage(webp(frame, lossy)), /valid/);
  await assert.rejects(prepareImage(webp(frame).slice(0, -1)), /valid/);
  await assert.rejects(prepareImage(webp(chunk("VP8 ", Buffer.alloc(10)))), /valid/);
  await assert.rejects(prepareImage(webp(frame, Buffer.alloc(10 * 1024 * 1024))), /10 MB/);
  assert.equal(decoded, false);
});
