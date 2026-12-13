/** Форматирование дат, чисел и строк для показа в интерфейсе. */

const MONTHS_GENITIVE = [
  "января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря",
];

/** Экранирование пользовательского текста перед вставкой в html. */
export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

/** ISO-дата -> «14:05». */
export function formatTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

/** ISO-дата -> «13 мая». */
export function formatDate(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return `${date.getDate()} ${MONTHS_GENITIVE[date.getMonth()]}`;
}

/** ISO-дата -> «13 мая, 14:05». */
export function formatDateTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return `${formatDate(iso)}, ${formatTime(iso)}`;
}

/** «Иванов Иван» -> «ИИ» для аватара. */
export function initials(name) {
  return String(name || "")
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("") || "?";
}

/** Сегодняшняя дата в формате для <input type="date">. */
export function todayIso() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/** Дата из <input type="date"> -> «13 мая». */
export function formatDateInput(isoDay) {
  const date = new Date(`${isoDay}T00:00:00`);
  if (Number.isNaN(date.getTime())) return isoDay;
  return formatDate(date);
}

/** Число с неразрывным пробелом в роли разделителя тысяч: «2 150». */
export function formatNumber(value) {
  return String(value).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00A0");
}

/** Вес с одним знаком после запятой: 74 -> «74.0», 78.45 -> «78.5». */
export function formatWeight(value) {
  return `${Number(value).toFixed(1)} кг`;
}
