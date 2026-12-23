// The preview canvas always keeps its original pixels. Inspect a thumbnail and
// create at most one temporary full-size canvas at a time for recognition.
function copy(source, width, height, angle = 0) {
  const canvas = source.ownerDocument.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width));
  canvas.height = Math.max(1, Math.round(height));
  const ctx = canvas.getContext("2d", { alpha: false });
  ctx.fillStyle = "white";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.translate(canvas.width / 2, canvas.height / 2);
  ctx.rotate(angle);
  ctx.imageSmoothingQuality = "high";
  return { canvas, ctx };
}

function grayscale({ data }) {
  const gray = new Uint8Array(data.length / 4);
  for (let i = 0; i < gray.length; i++) {
    gray[i] = (data[i * 4] + 2 * data[i * 4 + 1] + data[i * 4 + 2]) >> 2;
  }
  return gray;
}

export function inspectPhoto(source) {
  const scale = Math.min(1, 512 / Math.max(source.width, source.height));
  const { canvas, ctx } = copy(source, source.width * scale, source.height * scale);
  const { width, height } = canvas;
  ctx.drawImage(source, -width / 2, -height / 2, width, height);
  return textDirection(ctx.getImageData(0, 0, width, height));
}

// Locate strokes darker than both neighbours, ignoring most paper edges.
// Rotating the coordinates onto horizontal rows makes aligned text produce
// alternating peaks and gaps. Search a small range around either axis.
export function textDirection(image) {
  const { width, height } = image;
  const gray = grayscale(image);
  const ink = [];
  let contrast = 0;
  const r = 3;
  for (let y = r; y < height - r; y++) {
    for (let x = r; x < width - r; x++) {
      const i = y * width + x;
      const across = Math.min(gray[i - r], gray[i + r]);
      const down = Math.min(gray[i - r * width], gray[i + r * width]);
      const delta = Math.max(across, down) - gray[i];
      if (delta > 20) {
        ink.push(x, y);
        contrast += delta;
      }
    }
  }
  if (ink.length < 300) return { angle: 0, faint: false };

  const offset = width + height;
  const rows = new Uint32Array(2 * offset + 1);
  function alignment(angle) {
    const sin = Math.sin(angle * Math.PI / 180);
    const cos = Math.cos(angle * Math.PI / 180);
    rows.fill(0);
    for (let i = 0; i < ink.length; i += 2) {
      rows[Math.round(ink[i] * sin + ink[i + 1] * cos) + offset]++;
    }
    let score = 0;
    for (let i = 1; i < rows.length; i++) score += (rows[i] - rows[i - 1]) ** 2;
    return score;
  }

  function peak(axis) {
    const straight = alignment(axis);
    let best = { angle: axis, score: straight };
    for (let angle = axis - 12; angle <= axis + 12; angle += 0.5) {
      const score = alignment(angle);
      if (score > best.score) best = { angle, score };
    }
    // Avoid interpolating a straight image for a marginal improvement.
    if (Math.abs(best.angle - axis) < 1 || best.score < straight * 1.5) best.angle = axis;
    return best;
  }

  const horizontal = peak(0);
  const vertical = peak(90);
  const sideways = vertical.score > horizontal.score * (width > height ? 1 : 2);
  return {
    angle: sideways ? vertical.angle : horizontal.angle,
    faint: contrast / (ink.length / 2) < 40,
  };
}

// Estimate the background in a moving square. Keep running sums by column
// so the extra storage is one gray byte per pixel plus one row of counters.
export function evenLighting(image) {
  const { data, width, height } = image;
  const gray = grayscale(image);
  const radius = Math.max(12, Math.round(Math.min(width, height) / 30));
  const columns = new Uint32Array(width);
  for (let y = -radius; y < height; y++) {
    const top = y - radius - 1;
    const bottom = y + radius;
    for (let x = 0; x < width; x++) {
      if (bottom < height) columns[x] += gray[bottom * width + x];
      if (top >= 0) columns[x] -= gray[top * width + x];
    }
    if (y < 0) continue;
    const rows = Math.min(height, bottom + 1) - Math.max(0, top + 1);
    let sum = 0;
    for (let x = -radius; x < width; x++) {
      if (x + radius < width) sum += columns[x + radius];
      if (x > radius) sum -= columns[x - radius - 1];
      if (x < 0) continue;
      const count = Math.min(width, x + radius + 1) - Math.max(0, x - radius);
      const mean = sum / (rows * count);
      const i = y * width + x;
      const value = 255 - (mean - gray[i] - 2) * 510 / Math.max(50, mean);
      data[i * 4] = data[i * 4 + 1] = data[i * 4 + 2] = value;
    }
  }
}

// A separable 5-tap Gaussian (approximately sigma 1) reduces speckle on
// high-contrast thermal paper. Use the copy's red channel as scratch space.
export function smoothPrint(image) {
  const { data, width, height } = image;
  const gray = grayscale(image);
  function blur(values, i, step) {
    return (values[i - 2 * step] + 4 * values[i - step] + 6 * values[i] +
      4 * values[i + step] + values[i + 2 * step]) / 16;
  }
  for (let y = 0; y < height; y++) {
    for (let x = 2; x < width - 2; x++) {
      const i = y * width + x;
      data[i * 4] = blur(gray, i, 1);
    }
  }
  for (let i = 2 * width; i < gray.length - 2 * width; i++) {
    gray[i] = Math.round(blur(data, 4 * i, 4 * width));
  }
  for (let i = 0; i < gray.length; i++) {
    data[i * 4] = data[i * 4 + 1] = data[i * 4 + 2] = gray[i];
  }
}

export function enhancedCopy(source, { angle, faint }) {
  const radians = angle * Math.PI / 180;
  const cos = Math.abs(Math.cos(radians));
  const sin = Math.abs(Math.sin(radians));
  const w = source.width * cos + source.height * sin;
  const h = source.height * cos + source.width * sin;
  const scale = Math.min(1, Math.max(source.width, source.height) / Math.max(w, h));
  const { canvas, ctx } = copy(source, w * scale, h * scale, radians);
  const width = source.width * scale;
  const height = source.height * scale;
  ctx.drawImage(source, -width / 2, -height / 2, width, height);
  if (faint || !angle) {
    const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
    if (faint) evenLighting(image);
    else smoothPrint(image);
    ctx.putImageData(image, 0, 0);
  }
  return canvas;
}

// Compare whole readings, never splice OCR guesses together. Reward coverage
// and receipt-like text because a single token can have very high confidence.
export function assessRead({ text, confidence }) {
  const letters = text.match(/[a-z0-9]/gi)?.length || 0;
  const fraction = letters / Math.max(1, text.replace(/\s/g, "").length);
  const tokens = text.match(/[a-z]{3,}|\d{2,}/gi)?.length || 0;
  const price = /\d[.,]\d{2}\b/.test(text);
  const quality = Number.isFinite(confidence) ? confidence : 0;
  const weak = quality < 60 || fraction < 0.65 || tokens < 4 || !price;
  const score = !letters ? 0 :
    quality * Math.min(1, tokens / 6) * fraction +
    12 * Math.log2(1 + tokens) + (price ? 12 : 0);
  return { text, weak, score };
}

export async function readPhoto(source, read, onBest = () => {}) {
  const initial = await read(source);
  let best = { ...assessRead(initial), enhanced: false };
  onBest(best);
  const { angle, faint } = inspectPhoto(source);
  if (!angle && !faint && !best.weak && initial.confidence >= 70) return best;

  // A row projection cannot tell the top from the bottom of a sideways
  // receipt. Try the opposite direction only when the correction was weak.
  const sideways = Math.abs(angle) > 45;
  for (const rotation of sideways ? [angle, angle - 180] : [angle]) {
    const canvas = enhancedCopy(source, { angle: rotation, faint });
    try {
      const candidate = assessRead(await read(canvas));
      if (candidate.score > best.score + 2) {
        best = { ...candidate, enhanced: true, firstText: initial.text };
        onBest(best);
      }
      if (!candidate.weak) break;
    } finally {
      canvas.width = canvas.height = 0;
    }
  }
  return best;
}
