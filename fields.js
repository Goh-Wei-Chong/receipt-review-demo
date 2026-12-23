// All decisions are based on the text of the current receipt. Leave uncertain
// fields empty so the reviewer can supply a value from the image.
const months = "jan feb mar apr may jun jul aug sep oct nov dec".split(" ");
const currencyToken =
  /(?<![a-z])(SGD|S\$|MYR|RM|USD|US\$|AUD|A\$|CAD|C\$|NZD|NZ\$|HKD|HK\$|GBP|£|EUR|€|INR|₹|JPY|PHP|THB|IDR|CNY)(?![a-z])/gi;
const aliases = {
  S$: "SGD",
  RM: "MYR",
  US$: "USD",
  A$: "AUD",
  C$: "CAD",
  NZ$: "NZD",
  HK$: "HKD",
  "£": "GBP",
  "€": "EUR",
  "₹": "INR",
};

function unique(values) {
  const choices = new Set(values.filter(Boolean));
  return choices.size === 1 ? choices.values().next().value : "";
}

function readCurrency(text) {
  return unique(
    Array.from(text.matchAll(currencyToken), (hit) => {
      const token = hit[1].toUpperCase();
      return aliases[token] || token;
    }),
  );
}

function iso(year, month, day) {
  if (year < 100) year += 2000;
  const stamp = new Date(Date.UTC(year, month - 1, day));
  if (
    year < 1900 ||
    year > 2100 ||
    stamp.getUTCFullYear() !== year ||
    stamp.getUTCMonth() + 1 !== month ||
    stamp.getUTCDate() !== day
  )
    return "";
  return stamp.toISOString().slice(0, 10);
}

function readDate(line) {
  const numeric = line.match(/\b(\d{4}|\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})\b/);
  if (numeric) {
    const [a, b, c] = [numeric[1], numeric[3], numeric[4]].map(Number);
    if (numeric[1].length === 4) return iso(a, b, c);
    // 04/05/2026 could be April 5 or May 4.
    if (a <= 12 && b <= 12 && a !== b) return "";
    return a > 12 ? iso(c, b, a) : iso(c, a, b);
  }
  const words = line.toLowerCase().replace(/[-./, ]+/g, " ");
  const named = words.match(/\b(?:(\d{1,2}) *([a-z]{3,9})|([a-z]{3,9}) *(\d{1,2})) *(\d{4}|\d{2})\b/);
  if (!named) return "";
  const month = months.indexOf((named[2] || named[3]).slice(0, 3)) + 1;
  return iso(+named[5], month, +(named[1] || named[4]));
}

function readMerchant(lines) {
  for (const line of lines.slice(0, 8)) {
    const name = line.replace(/^[^a-z0-9]+|[^a-z0-9.)]+$/gi, "");
    if (name.length > 100 || !/[a-z]{2}/i.test(name)) continue;
    if (/^(?:item|qty|subtotal|grand total|total|amount due)\b/i.test(name)) break;
    if (
      /^(?:date|time|cashier|order|table|terminal|invoice|tel|phone|gst|vat|www|http|address)\b/i.test(
        name,
      )
    )
      continue;
    if (/^(?:served by|thank you|welcome to)\b/i.test(name)) continue;
    if (/\b(?:receipt|fictional|duplicate|customer copy|tax invoice|sample only)\b/i.test(name))
      continue;
    if (/^\d+\s|\d{5}|@|\d[.:/]\d/.test(name) || readDate(name)) continue;
    return name;
  }
  return "";
}

function stripMoneyLabels(text) {
  return text
    .replace(currencyToken, " ")
    .replace(/[:=$£€₹*]/g, "")
    .replace(/\(\s*\)/g, "")
    .trim();
}

function readTotal(lines) {
  const payable = [],
    totals = [],
    uncertain = [];
  let negative = false;
  for (const [i, line] of lines.entries()) {
    const label = line.match(
      /^[^a-z0-9]*(grand\s*total|total\s*(?:due|payable|amount(?: due)?|to pay)|amount\s*(?:due|payable)|net[a-z]?\s*total|total)/i,
    );
    if (!label) continue;
    const suffix = line
      .slice(label[0].length)
      .replace(/\b(?:incl(?:uding)?\.?|with)\s+(?:gst|vat|tax)\b/i, "");
    const rest = stripMoneyLabels(suffix);
    const next = lines[i + 1] || "";
    const amount = rest || stripMoneyLabels(next);
    if (/^(?:[-−–(]\s*\d|\d[\d., ]*[-−–]$)/.test(amount)) negative = true;
    if (!/^(?:\d{1,9}|\d{1,3}(?:,\d{3}){1,2})(?:\.\s*\d{1,2})?$/.test(amount)) continue;
    const value = Number(amount.replace(/[,\s]/g, "")).toFixed(2);
    // A damaged "net total" label can veto a conflicting guess, but cannot
    // supply a new amount on its own.
    const group = /^net[a-z]\s*total/i.test(label[1])
      ? uncertain
      : label[1].toLowerCase() === "total" ? totals : payable;
    group.push({ value, currency: readCurrency(rest ? suffix : suffix + " " + next) });
  }
  const candidates = payable.length ? payable : totals;
  const total = unique(candidates.map((row) => row.value));
  const conflict = negative || (candidates.length > 0 && !total) ||
    uncertain.some((row) => total && row.value !== total);
  return {
    total: conflict ? "" : total,
    conflict,
    currency: unique(candidates.map((row) => row.currency)),
  };
}

function normalizedLines(text) {
  return text
    .normalize("NFKC")
    .split(/\r?\n/)
    .map((s) => s.trim().replace(/\s+/g, " "))
    .filter(Boolean);
}

export function extractFields(text, firstText = "") {
  const lines = normalizedLines(text);
  const { total, currency } = readTotal(lines);
  const first = firstText && readTotal(normalizedLines(firstText));
  const disputed = first && (first.conflict || (first.total && first.total !== total));
  const dates = lines.filter((line) => !/\b(?:expires?|expiry|valid until|due date)\b/i.test(line));
  const labelled = dates.filter((line) => /\bdate\b/i.test(line));
  return {
    merchant: readMerchant(lines),
    date: unique((labelled.length ? labelled : dates).map(readDate)),
    currency: currency || readCurrency(lines.join("\n")),
    total: disputed ? "" : total,
  };
}
