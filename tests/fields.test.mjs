import assert from "node:assert/strict";
import test from "node:test";
import { extractFields } from "../fields.js";

test("reads a complete receipt without treating payment or change as the price", () => {
  const text = [
    "DEMO CAFE",
    "FICTIONAL SAMPLE RECEIPT",
    "Date: 2026-12-04",
    "Coffee SGD 4.50",
    "Sandwich SGD 8.00",
    "TOTAL SGD 12.50",
    "CASH 20.00",
    "CHANGE 7.50",
  ].join("\n");
  assert.deepEqual(extractFields(text), {
    merchant: "DEMO CAFE",
    date: "2026-12-04",
    currency: "SGD",
    total: "12.50",
  });
});

test("handles English month names, receipt headers and multiple total labels", () => {
  const text =
    "*** TAX INVOICE ***\nPAPER & PINE\n16 MAR 2026\nSUB TOTAL 26.00\nTOTAL TAX 2.40\nGRAND TOTAL (SGD) 28.40";
  assert.deepEqual(extractFields(text), {
    merchant: "PAPER & PINE",
    date: "2026-03-16",
    currency: "SGD",
    total: "28.40",
  });
  const split = "DAWN BAKERY\n28 JAN 2026\nAmount due:\nS$9.80\nValid until 28 JAN 2027";
  assert.deepEqual(extractFields(split), {
    merchant: "DAWN BAKERY",
    date: "2026-01-28",
    currency: "SGD",
    total: "9.80",
  });
});

test("uses the currency next to the payable amount", () => {
  const mixed = "North Books\nJAN 2, 2025\nUSD 1 = RM 4.40\nTotal RM1,024.50";
  assert.deepEqual(extractFields(mixed), {
    merchant: "North Books",
    date: "2025-01-02",
    currency: "MYR",
    total: "1024.50",
  });
  assert.equal(extractFields("TOTAL 18.50USD").currency, "USD");
  assert.equal(extractFields("TOTAL 18.50USD").total, "18.50");
  assert.equal(extractFields("TOTAL US$12.9").total, "12.90");
  assert.equal(extractFields("TOTAL MYR 18").currency, "MYR");
  assert.equal(extractFields("TOTALSGD15.00").total, "15.00");
  assert.equal(extractFields("TOTAL (incl. GST) $7.60").total, "7.60");
});

test("asks for review when the fields cannot be inferred reliably", () => {
  assert.deepEqual(
    extractFields("RECEIPT\nDate 02/03/2025\nSubtotal $15.00\nTotal tax $1.00\nCash $20.00"),
    { merchant: "", date: "", currency: "", total: "" },
  );
  assert.equal(extractFields("TOTAL $22.00\nTOTAL $23.00").total, "");
  assert.equal(extractFields("TOTAL -SGD 5.00").total, "");
  assert.equal(extractFields("TOTAL (4.00)").total, "");
  assert.equal(extractFields("TOTAL $19.99").currency, "");
});

test("checks calendar dates and both unambiguous numeric orders", () => {
  assert.equal(extractFields("Date: 29/02/2024").date, "2024-02-29");
  assert.equal(extractFields("Date: 02/29/2024").date, "2024-02-29");
  assert.equal(extractFields("Date: 29/02/2025").date, "");
  assert.equal(extractFields("Date: 2025-13-01").date, "");
  assert.equal(extractFields("16MAR2026").date, "2026-03-16");
});

test("a clearer scan cannot override negative or conflicting totals", () => {
  const adjusted = "DEMO CAFE\nTotal Amount: $6.20";
  for (const first of [
    "TOTAL SGD -6.20",
    "TOTAL ($6.20)",
    "TOTAL 6.20-",
    "TOTAL $8.20",
    "TOTAL $6.20\nTOTAL $8.20",
  ]) {
    assert.equal(extractFields(adjusted, first).total, "");
  }
  assert.equal(extractFields(adjusted + "\nNeti Total: $8.20").total, "");
  assert.equal(extractFields(adjusted + "\nNett Total: $6.20").total, "6.20");
  assert.equal(extractFields(adjusted, "|||").total, "6.20");
});
