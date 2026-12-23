import assert from "node:assert/strict";
import test from "node:test";
import { csvFor, validateFields } from "../review.js";

const sample = { merchant: "Demo Cafe", date: "2024-02-29", currency: "SGD", total: "12.50" };

test("normalizes corrections without changing a draft or shifting a leap day", () => {
  const draft = { ...sample, merchant: "  Demo  Cafe ", currency: "sgd", total: "12.5" };
  assert.deepEqual(validateFields(draft), { fields: sample, errors: {} });
  assert.equal(draft.total, "12.5");
  assert.equal(validateFields({ ...sample, total: "0" }).fields.total, "0.00");
});

test("flags only fields that need a correction", () => {
  for (const date of ["2025-02-29", "2025-04-31", "01/02/2026", ""]) {
    assert.deepEqual(Object.keys(validateFields({ ...sample, date }).errors), ["date"]);
  }
  for (const total of ["-1", "0.001", "1e3", "999999999.01", ""]) {
    assert.deepEqual(Object.keys(validateFields({ ...sample, total }).errors), ["total"]);
  }
  const { errors } = validateFields({ ...sample, merchant: " ", currency: "$" });
  assert.deepEqual(Object.keys(errors), ["merchant", "currency"]);
});

test("exports approved entries only, escaping quotes and protecting spreadsheet cells", () => {
  const entry = (merchant) => ({ approved: true, fields: { ...sample, merchant } });
  const csv = csvFor([
    { ...entry("Unapproved"), approved: false },
    entry('Cafe, "East"'),
    entry(" =SUM(1,2)"),
    entry("\t@demo"),
  ]);
  assert.equal(
    csv,
    "Merchant,Date,Currency,Total\r\n" +
      '"Cafe, ""East""","2024-02-29","SGD","12.50"\r\n' +
      '"\' =SUM(1,2)","2024-02-29","SGD","12.50"\r\n' +
      '"\'\t@demo","2024-02-29","SGD","12.50"\r\n',
  );
});
