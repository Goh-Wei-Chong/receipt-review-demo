const currencies = Intl.supportedValuesOf ? new Set(Intl.supportedValuesOf("currency")) : null;

export function validateFields(draft) {
  const fields = {
    merchant: draft.merchant.trim().replace(/\s+/g, " "),
    date: draft.date.trim(),
    currency: draft.currency.trim().toUpperCase(),
    total: draft.total.trim(),
  };
  const errors = {};
  if (!fields.merchant || fields.merchant.length > 120) {
    errors.merchant = "Enter a merchant name of up to 120 characters.";
  }
  const date = new Date(fields.date + "T00:00:00Z");
  if (
    !/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(fields.date) ||
    Number.isNaN(date.getTime()) ||
    date.toISOString().slice(0, 10) !== fields.date
  ) {
    errors.date = "Enter a valid date in YYYY-MM-DD format.";
  }
  if (!/^[A-Z]{3}$/.test(fields.currency) || (currencies && !currencies.has(fields.currency))) {
    errors.currency = "Use a currency code such as SGD or USD.";
  }
  if (!/^\d{1,9}(?:\.\d{1,2})?$/.test(fields.total) || Number(fields.total) > 999999999) {
    errors.total = "Enter 0 to 999999999 with up to two decimal places.";
  } else {
    fields.total = Number(fields.total).toFixed(2);
  }
  return { fields, errors };
}

function csvCell(value) {
  // CSV quoting alone won't stop a spreadsheet from evaluating a formula.
  const unsafe = /^[\t\n\r]|^[\s\p{Cc}\p{Cf}]*[=+@-]/u.test(value.normalize("NFKC"));
  return '"' + (unsafe ? "'" : "") + value.replaceAll('"', '""') + '"';
}

export function csvFor(entries) {
  const lines = ["Merchant,Date,Currency,Total"];
  for (const { approved, fields } of entries) {
    if (approved !== true) continue;
    lines.push([fields.merchant, fields.date, fields.currency, fields.total].map(csvCell).join(","));
  }
  return lines.join("\r\n") + "\r\n";
}
