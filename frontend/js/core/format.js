/* Numbers, money and dates the way they are written in India. */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const NONE = "–";
const missing = (value) => value === null || value === undefined || Number.isNaN(value);
const formatters = new Map();

function grouped(value, digits) {
  if (!formatters.has(digits)) {
    formatters.set(digits, new Intl.NumberFormat("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits }));
  }
  return formatters.get(digits).format(value);
}

export const number = (value, digits = 0) => (missing(value) ? NONE : grouped(value, digits));

export function money(value, paise = false) {
  if (missing(value)) return NONE;
  return `${value < 0 ? "−" : ""}₹${grouped(Math.abs(value), paise ? 2 : 0)}`;
}

/** ₹3.93 crore, ₹4.2 lakh, or the full figure when it is small. */
export function moneyShort(value) {
  if (missing(value)) return NONE;
  const size = Math.abs(value);
  const sign = value < 0 ? "−" : "";
  if (size >= 1e7) return `${sign}₹${grouped(size / 1e7, size >= 1e9 ? 0 : 2)} crore`;
  if (size >= 1e5) return `${sign}₹${grouped(size / 1e5, 2)} lakh`;
  return money(value);
}

const trim = (value) => String(Number(value.toFixed(1)));

/** Short form for chart axes: 30k, 4.5 L, 2 Cr. */
export function tick(value) {
  const size = Math.abs(value);
  const sign = value < 0 ? "−" : "";
  if (size >= 1e7) return `${sign}${trim(size / 1e7)} Cr`;
  if (size >= 1e5) return `${sign}${trim(size / 1e5)} L`;
  if (size >= 1e4) return `${sign}${trim(size / 1e3)}k`;
  return sign + (size >= 1000 ? grouped(size, 0) : trim(size));
}
export const moneyTick = (value) => (value < 0 ? "−₹" : "₹") + tick(Math.abs(value));

export function percent(share, digits = 1) {
  if (missing(share)) return NONE;
  return `${(share * 100).toFixed(digits).replace("-", "−")}%`;
}
export const percentTick = (share) => `${trim(share * 100)}%`;

export function signed(value, format = number) {
  if (missing(value)) return NONE;
  return (value > 0 ? "+" : "") + format(value);
}

export function plural(count, one, many = `${one}s`) {
  return `${number(count)} ${count === 1 ? one : many}`;
}

/** Data times carry no zone and are shown exactly as recorded. Server times end in Z and become local. */
export function parse(text) {
  if (!text) return null;
  const parts = /^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d))?)?/.exec(text);
  if (!parts || /(Z|[+-]\d\d:\d\d)$/.test(text)) return new Date(text);
  const [, year, month, day, hour = 0, minute = 0, second = 0] = parts;
  return new Date(+year, +month - 1, +day, +hour, +minute, +second);
}

const two = (value) => String(value).padStart(2, "0");

export function date(text, year = true) {
  const when = parse(text);
  return when ? `${when.getDate()} ${MONTHS[when.getMonth()]}${year ? ` ${when.getFullYear()}` : ""}` : NONE;
}
export function weekdayDate(text) {
  const when = parse(text);
  return when ? `${DAYS[when.getDay()]} ${date(text, false)}` : NONE;
}
export function time(text) {
  const when = parse(text);
  return when ? `${two(when.getHours())}:${two(when.getMinutes())}` : NONE;
}
export const dateTime = (text, year = true) => (text ? `${date(text, year)}, ${time(text)}` : NONE);
export const isoDay = (text) => (text ? text.slice(0, 10) : "");

export function dateRange(start, end) {
  if (!start || !end) return NONE;
  const sameYear = parse(start).getFullYear() === parse(end).getFullYear();
  return isoDay(start) === isoDay(end) ? date(start) : `${date(start, !sameYear)} to ${date(end)}`;
}

export function timeRange(start, end) {
  return isoDay(start) === isoDay(end) ? `${dateTime(start, false)} to ${time(end)}` : `${dateTime(start, false)} to ${dateTime(end, false)}`;
}

export function ago(text) {
  const seconds = Math.max(0, (Date.now() - parse(text)) / 1000);
  if (seconds < 50) return "just now";
  if (seconds < 3000) return `${plural(Math.max(1, Math.round(seconds / 60)), "minute")} ago`;
  if (seconds < 80_000) return `${plural(Math.max(1, Math.round(seconds / 3600)), "hour")} ago`;
  if (seconds < 2_000_000) return `${plural(Math.max(1, Math.round(seconds / 86_400)), "day")} ago`;
  return date(text);
}

export function minutes(value) {
  if (missing(value)) return NONE;
  if (value < 60) return `${Math.round(value)} min`;
  const hours = Math.floor(value / 60);
  const rest = Math.round(value % 60);
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

export const milliseconds = (value) => (missing(value) ? NONE : value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`);

export function bytes(size) {
  if (size < 1024) return `${size} bytes`;
  return size < 1024 * 1024 ? `${Math.round(size / 1024)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`;
}

export function join(items, last = "and") {
  if (items.length < 2) return items.join("");
  return `${items.slice(0, -1).join(", ")} ${last} ${items.at(-1)}`;
}
/** Lower case for use inside a sentence. Names such as UPI keep their capitals. */
export const inline = (text) => (/^[A-Z]{2}/.test(text) ? text : text[0].toLowerCase() + text.slice(1));
export const sentence = (text) => (text ? text[0].toUpperCase() + text.slice(1).replaceAll("_", " ") : "");
export { NONE };
