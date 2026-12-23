// All decisions are based on the text of the current receipt. Leave uncertain
// fields empty so the reviewer can supply a value from the image.
const months = "jan feb mar apr may jun jul aug sep oct nov dec".split(" ");
const weekdays = "sunday monday tuesday wednesday thursday friday saturday".split(" ");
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

function dateByWeekday(line, numeric, candidates) {
  const before = line.slice(0, numeric.index).match(/\b([a-z]+)[ (),.]*$/i);
  const after = line.slice(numeric.index + numeric[0].length).match(/^[ (),.]*([a-z]+)\b/i);
  const days = [before, after].filter(Boolean).map((match) => {
    const word = match[1].toLowerCase();
    return weekdays.findIndex((day) => word === day || word === day.slice(0, 3));
  }).filter((day) => day >= 0);
  if (new Set(days).size !== 1) return "";
  return unique(candidates.filter((date) => date && new Date(date).getUTCDay() === days[0]));
}

function readDate(line) {
  // Recognition sometimes joins adjacent date and time boxes.
  line = line.replace(
    /(\b\d{1,2}[-/.]\d{1,2}[-/.]\d{4})(?=(?:[01]\d|2[0-3]):[0-5]\d\b)/,
    "$1 ",
  );
  const numeric = line.match(/\b(\d{4}|\d{1,2}) *([-/.]) *(\d{1,2}) *\2 *(\d{4}|\d{2})\b/);
  if (numeric) {
    const [a, b, c] = [numeric[1], numeric[3], numeric[4]].map(Number);
    if (numeric[1].length === 4) return iso(a, b, c);
    // An adjacent weekday can disambiguate the month and day only if it
    // matches exactly one calendar date.
    if (a <= 12 && b <= 12 && a !== b) {
      return dateByWeekday(line, numeric, [iso(c, b, a), iso(c, a, b)]);
    }
    return a > 12 ? iso(c, b, a) : iso(c, a, b);
  }
  const words = line.toLowerCase().replace(/[-./, ]+/g, " ");
  const named = words.match(/\b(?:(\d{1,2}) *([a-z]{3,9})|([a-z]{3,9}) *(\d{1,2})) *(\d{4}|\d{2})\b/);
  if (!named) return "";
  const month = months.indexOf((named[2] || named[3]).slice(0, 3)) + 1;
  return iso(+named[5], month, +(named[1] || named[4]));
}

function readMerchant(lines) {
  const headers = [];
  for (const line of lines.slice(0, 8)) {
    const name = line.replace(/^[^a-z0-9]+|[^a-z0-9.)]+$/gi, "");
    if (name.length > 100 || !/[a-z]{2}/i.test(name)) continue;
    // A logo can produce a short run of identical glyphs above the shop name.
    if (line === lines[0] && /^([a-z])\1{2,}$/i.test(name) && /[a-z]{3,} [a-z]{3,}/i.test(lines[1])) {
      continue;
    }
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
    headers.push(name);
  }
  // A watermark can precede the shop name. Use a printed domain only to
  // corroborate a complete header, never to generate a merchant name.
  const compact = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
  const website = /\bwww\.([a-z0-9][a-z0-9-]{2,})\.(?:(?:com|co|org|net)\.)?[a-z]{2,}(?![a-z0-9-]|\.[a-z0-9])/gi;
  const domains = new Set(Array.from(lines.join("\n").matchAll(website), (m) => compact(m[1])));
  return unique(headers.filter((name) => domains.has(compact(name)))) || headers[0] || "";
}

function stripMoneyLabels(text) {
  return text
    .replace(currencyToken, " ")
    .replace(/[:=$£€₹*]/g, "")
    .replace(/\(\s*\)/g, "")
    .trim();
}

function confirmedCardAmount(lines, amount, currency) {
  if (lines.some((line) => /^(?:cash|gift card|voucher|split tender|partial payment)\b/i.test(line)))
    return false;
  const card = /^(?:visa|master\s*card|amex|american express|diners(?: club)?|discover|(?:credit|debit) card)\b/i;
  const tenders = lines.filter((line) => card.test(line));
  if (tenders.length !== 1) return false;
  const suffix = tenders[0].replace(card, "");
  const tenderCurrency = readCurrency(suffix);
  return (!currency || !tenderCurrency || currency === tenderCurrency) &&
    stripMoneyLabels(suffix) === amount;
}

function confirmedCashAmount(lines) {
  // Accept a printed, tax-inclusive subtotal only if one cash settlement
  // verifies it exactly. Never infer the purchase price from cash alone.
  if (!lines.some((line) => /^total (qty|quantity)\s*:?\s*\d+$/i.test(line)) ||
      !lines.some((line) => /\b(gst|vat|tax) inclusive\b/i.test(line)) ||
      lines.some((line) => /^(?:total(?! (qty|quantity)\b)|grand total|net total|amount due|visa|master|amex|diners|debit|credit|card|nets|voucher|gift card|split tender|partial payment)\b/i.test(line)))
    return "";
  const amounts = [];
  const currencies = new Set();
  for (const label of [/^sub[ -]?total\b/i, /^cash\b/i, /^change\b/i]) {
    const matches = lines.filter((line) => label.test(line));
    if (matches.length !== 1) return "";
    const suffix = matches[0].replace(label, "");
    const currency = readCurrency(suffix);
    if (currency) currencies.add(currency);
    const amount = stripMoneyLabels(suffix);
    if (!/^\d{1,9}\.\d{2}$/.test(amount)) return "";
    amounts.push(Number(amount.replace(".", "")));
  }
  const [subtotal, cash, change] = amounts;
  return currencies.size <= 1 && cash - change === subtotal ? (subtotal / 100).toFixed(2) : "";
}

function readTotal(lines) {
  const payable = [],
    totals = [],
    uncertain = [];
  let negative = false;
  for (const [i, line] of lines.entries()) {
    const counted = /^[1-9]\d{0,2} +(?=total\b)/i;
    const row = line.replace(counted, "");
    const label = row.match(
      /^[^a-z0-9]*(grand\s*total|total\s*(?:due|payable|amount(?: due)?|to pay)|amount\s*(?:due|payable)|net[a-z]?\s*total|total)/i,
    );
    if (!label) continue;
    const suffix = row
      .slice(label[0].length)
      .replace(/\b(?:incl(?:uding)?\.?|with)\s+(?:gst|vat|tax)\b/i, "");
    const rest = stripMoneyLabels(suffix);
    const next = lines[i + 1] || "";
    const amount = rest || stripMoneyLabels(next);
    if (/^(?:[-−–(]\s*\d|\d[\d., ]*[-−–]$)/.test(amount)) negative = true;
    if (!/^(?:\d{1,9}|\d{1,3}(?:,\d{3}){1,2})(?:\.\s*\d{1,2})?$/.test(amount)) continue;
    // Some tills print an item count just before "Total". Require an
    // independent card tender to confirm the same amount including cents.
    if (row !== line && (!/\.\d{2}$/.test(rest) ||
        !confirmedCardAmount(lines, rest, readCurrency(suffix)))) continue;
    const value = Number(amount.replace(/[,\s]/g, "")).toFixed(2);
    // A damaged "net total" label can veto a conflicting guess, but cannot
    // supply a new amount on its own.
    const group = /^net(?!t)[a-z]\s*total/i.test(label[1])
      ? uncertain
      : label[1].toLowerCase() === "total" ? totals : payable;
    group.push({ value, currency: readCurrency(rest ? suffix : suffix + " " + next) });
  }
  const candidates = payable.length ? payable : totals;
  const total = candidates.length ? unique(candidates.map((row) => row.value)) : confirmedCashAmount(lines);
  // A dropped decimal point can turn a small expense into a large one.
  // If another total line shows the same digits as cents, ask for review.
  const decimal = (Number(total) / 100).toFixed(2);
  const ambiguousDecimal = Number(total) >= 100 && total.endsWith(".00") &&
    lines.some((line) => /^total/i.test(line) && line.endsWith(decimal));
  const conflict = negative || ambiguousDecimal || (candidates.length > 0 && !total) ||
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
