import { samples } from "./samples.js";
import { extractFields } from "./fields.js";
import { validateFields, csvFor } from "./review.js";
import { prepareImage, recognize } from "./ocr.js";

const byId = (id) => document.getElementById(id);
const inputs = [...byId("fields").querySelectorAll("input")];
const sampleSet = () =>
  samples.map(({ image, text }, index) => {
    const fields = extractFields(text);
    return { image, text, sample: index + 1, original: fields, fields: { ...fields }, approved: false };
  });

// Only this page owns these objects. No database, shared cache or browser storage.
let entries = sampleSet();
let selected = 0;
let rawMode = false;
let scanning = false;
const current = () => entries[selected];
const approvedEntries = () => entries.filter((item) => item.approved);
const fileLimit = 6;

function notify(message = "") {
  byId("notice").hidden = !message;
  byId("notice").textContent = message;
}

function displaySource() {
  const entry = current();
  const paper = byId("paper");
  if (entry.sample) {
    const image = new Image();
    image.alt = "Fictional sample receipt " + entry.sample;
    image.src = entry.image;
    paper.replaceChildren(image);
  } else {
    paper.replaceChildren(entry.canvas);
  }
  paper.classList.toggle("original", !entry.sample);
  byId("position").textContent = entry.sample
    ? "Sample " + entry.sample + " of " + samples.length
    : "Image " + (selected + 1 - samples.length) + " of " + (entries.length - samples.length);
  byId("raw-text").textContent = entry.text || (scanning ? "Reading the image…" : "No readable text.");
  setMode(rawMode);
}

function setMode(raw) {
  rawMode = raw;
  byId("image-tab").setAttribute("aria-pressed", !raw);
  byId("raw-tab").setAttribute("aria-pressed", raw);
  byId("paper").hidden = raw;
  byId("raw-text").hidden = !raw;
  byId("raw-text").scrollTop = 0;
  const action = raw ? "Enlarge OCR text" : "Enlarge image";
  byId("enlarge").setAttribute("aria-label", action);
  byId("enlarge").title = action;
}

function updateField(input, error) {
  const note = input.closest("label").querySelector("small");
  const original = current().original[input.id];
  input.setAttribute("aria-invalid", Boolean(error));
  note.classList.toggle("error", Boolean(error));
  note.textContent = error || (original === input.value ? "" : "OCR read “" + (original || "—") + "”");
}

function renderForm() {
  const entry = current();
  for (const input of inputs) {
    input.value = entry.fields[input.id];
    updateField(input);
  }
  byId("count").textContent = approvedEntries().length;
  byId("fields").disabled = entry.approved || scanning;
  byId("status").textContent = scanning ? "Scanning" : entry.approved ? "Approved" : "Needs review";
  byId("status").classList.toggle("approved", entry.approved);
  let hint = "Compare with the receipt and edit any field.";
  if (entry.engine === "Tesseract") {
    hint = "PaddleOCR was unavailable. Check this Tesseract fallback against the image.";
  } else if (entry.engine) {
    hint = entry.engine + (entry.enhanced ? " used an adjusted copy." : " read this image.");
    hint += " Check the details before approving.";
  }
  if (entry.approved) hint = "Added to your ledger and ready to export.";
  if (scanning) hint = "Reading the image on your device…";
  byId("hint").textContent = hint;
  byId("approve").parentElement.hidden = entry.approved;
  byId("approved-actions").hidden = !entry.approved;
}

function showEntry(index) {
  if (scanning) return;
  selected = (index + entries.length) % entries.length;
  notify();
  displaySource();
  renderForm();
}

function showLedger(open) {
  if (scanning) return;
  byId("ledger").hidden = !open;
  byId("desk").hidden = open;
  byId(open ? "ledger-tab" : "desk-tab").setAttribute("aria-current", "page");
  byId(open ? "desk-tab" : "ledger-tab").removeAttribute("aria-current");
  if (open) renderLedger();
  window.scrollTo(0, 0);
}

function renderLedger() {
  const approved = approvedEntries();
  byId("export").disabled = !approved.length;
  byId("empty").hidden = Boolean(approved.length);
  byId("entries").hidden = !approved.length;
  const tbody = document.querySelector("tbody");
  tbody.replaceChildren();
  const totals = new Map();
  for (const entry of approved) {
    const { merchant, date, currency, total } = entry.fields;
    const row = tbody.insertRow();
    for (const value of [merchant, date, currency, total]) row.insertCell().textContent = value;
    const open = document.createElement("button");
    open.textContent = "Open";
    open.setAttribute("aria-label", "Open " + merchant);
    open.onclick = () => {
      showEntry(entries.indexOf(entry));
      showLedger(false);
    };
    row.insertCell().append(open);
    totals.set(currency, (totals.get(currency) || 0) + Math.round(Number(total) * 100));
  }
  byId("totals").replaceChildren();
  for (const [currency, cents] of totals) {
    const total = document.createElement("strong");
    total.textContent = currency + " " + (cents / 100).toFixed(2);
    byId("totals").append(total);
  }
}

function confirmAction(title, description, label, action) {
  const dialog = byId("confirm");
  dialog.querySelector("h2").textContent = title;
  dialog.querySelector("p").textContent = description;
  byId("proceed").textContent = label;
  byId("proceed").onclick = () => {
    dialog.close();
    action();
  };
  dialog.showModal();
}

function zoom() {
  const content = byId("large-content");
  const node = rawMode ? byId("raw-text") : byId("paper").firstElementChild;
  const copy = node.cloneNode(true);
  copy.removeAttribute("id");
  if (node instanceof HTMLCanvasElement) copy.getContext("2d").drawImage(node, 0, 0);
  content.replaceChildren(copy);
  byId("large").showModal();
}

function setBusy(flag) {
  scanning = flag;
  for (const id of ["file", "run", "previous", "next", "approve", "reset", "ledger-tab", "desk-tab"]) {
    byId(id).disabled = flag;
  }
  byId("fields").disabled = flag || current().approved;
  byId("review").setAttribute("aria-busy", flag);
  document.querySelector(".progress").hidden = !flag;
  if (flag) updateProgress(0);
}

function updateProgress(fraction, retrying = false, stage) {
  const percent = Math.round(fraction * 100);
  const label = stage || (retrying ? "Checking another scan" : "Reading receipt");
  byId("scanning").textContent = label + " · " + percent + "%";
  document.querySelector("progress").value = percent;
}

async function scan(file) {
  if (scanning) return;
  if (file && entries.length >= samples.length + fileLimit) {
    notify("This tab holds up to six images. Export approved entries and reset the demo to add more.");
    return;
  }
  setBusy(true);
  notify();
  try {
    let canvas;
    if (file) {
      canvas = await prepareImage(file);
      const fields = extractFields("");
      entries.push({ canvas, fields, original: { ...fields }, text: "", approved: false });
      selected = entries.length - 1;
      rawMode = false;
    } else if (current().sample) {
      const image = byId("paper").querySelector("img");
      await image.decode();
      canvas = document.createElement("canvas");
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      canvas.getContext("2d").drawImage(image, 0, 0);
    } else {
      canvas = current().canvas;
    }
    renderForm();
    displaySource();
    const { text, weak, enhanced, engine, firstText } = await recognize(canvas, updateProgress);
    const fields = extractFields(text, firstText);
    Object.assign(current(), {
      text, enhanced, engine, original: fields, fields: { ...fields }, approved: false,
    });
    if (weak) {
      const message = text.trim() ? "Some text may be wrong." : "No text was detected.";
      notify(message + " Check the fields or retake the photo upright, cropped closely and evenly lit.");
    } else if (Object.values(fields).some((value) => !value))
      notify("Some details were unclear. Fill in the missing fields before approving.");
  } catch (err) {
    notify(
      err instanceof Error && err.name === "Error"
        ? err.message
        : "Could not read that image. Try another JPEG, PNG or still WebP.",
    );
  } finally {
    setBusy(false);
    displaySource();
    renderForm();
  }
}

byId("run").onclick = () => {
  if (inputs.some((input) => input.value !== current().original[input.id])) {
    confirmAction(
      "Replace your edits?",
      "Running OCR again will replace your edits on this receipt.",
      "Run OCR",
      () => scan(),
    );
  } else scan();
};
byId("file").onchange = (event) => {
  const [file] = event.target.files;
  event.target.value = "";
  if (file) scan(file);
};
const drop = document.querySelector(".drop");
window.addEventListener("dragover", (event) => {
  event.preventDefault();
  if (!scanning && !byId("desk").hidden && !document.querySelector("dialog[open]")) drop.hidden = false;
});
window.addEventListener("dragleave", (event) => {
  if (!event.relatedTarget) drop.hidden = true;
});
window.addEventListener("drop", (event) => {
  event.preventDefault();
  const enabled = !drop.hidden;
  drop.hidden = true;
  if (enabled && event.dataTransfer.files.length) scan(event.dataTransfer.files[0]);
});

for (const input of inputs)
  input.oninput = () => {
    current().fields[input.id] = input.value;
    updateField(input);
  };
byId("review").onsubmit = (event) => {
  event.preventDefault();
  if (scanning || current().approved) return;
  const { fields, errors } = validateFields(
    Object.fromEntries(inputs.map((input) => [input.id, input.value])),
  );
  if (Object.keys(errors).length) {
    for (const input of inputs) updateField(input, errors[input.id]);
    byId(Object.keys(errors)[0]).focus();
    return;
  }
  Object.assign(current(), { fields, approved: true });
  notify();
  renderForm();
  byId("view-ledger").focus({ preventScroll: true });
};
byId("edit").onclick = () => {
  current().approved = false;
  renderForm();
  byId("merchant").focus();
};
byId("export").onclick = () => {
  if (!approvedEntries().length) return;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([csvFor(entries)], { type: "text/csv;charset=utf-8" }));
  link.download = "receipt-review-demo.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
byId("reset").onclick = () =>
  confirmAction(
    "Reset this demo?",
    "This clears your images, edits and approved entries from this tab.",
    "Reset demo",
    () => {
      entries = sampleSet();
      rawMode = false;
      showEntry(0);
      showLedger(false);
    },
  );
byId("next").onclick = () => showEntry(selected + 1);
byId("previous").onclick = () => showEntry(selected - 1);
byId("desk-tab").onclick = byId("return").onclick = () => showLedger(false);
byId("ledger-tab").onclick = byId("view-ledger").onclick = () => showLedger(true);
byId("raw-tab").onclick = () => setMode(true);
byId("image-tab").onclick = () => setMode(false);
byId("enlarge").onclick = byId("paper").onclick = zoom;
byId("info").onclick = () => byId("about").showModal();
byId("cancel").onclick = () => byId("confirm").close();
byId("large").onclose = () => byId("large-content").replaceChildren();
for (const button of document.querySelectorAll(".close"))
  button.onclick = () => button.closest("dialog").close();
showEntry(0);
