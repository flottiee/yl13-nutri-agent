/**
 * Дневник тренировок (экран «Прогресс»).
 * Backend пока не хранит прогресс — данные живут в localStorage браузера.
 * Записи, добавленные при первом открытии, помечены is_demo и их можно
 * удалить одной кнопкой.
 */
import { loadJSON, saveJSON } from "../lib/storage.js";

const KEY = "journal";

function isoDayAgo(days) {
  const date = new Date();
  date.setDate(date.getDate() - days);
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

let nextId = 1;

function demoEntry(name, kind, value, secondary, comment, daysAgo) {
  return { id: `demo-${nextId++}`, name, kind, value, secondary, comment, date: isoDayAgo(daysAgo), is_demo: true };
}

function demoEntries() {
  return [
    // Прогрессия жима гантелей за 6 недель — как в референс-макете.
    demoEntry("Жим гантелей 30°", "strength", 24, "4 × 8", "Начало цикла", 35),
    demoEntry("Жим гантелей 30°", "strength", 26, "4 × 8", "", 28),
    demoEntry("Жим гантелей 30°", "strength", 28, "4 × 9", "", 21),
    demoEntry("Жим гантелей 30°", "strength", 30, "4 × 8", "", 14),
    demoEntry("Жим гантелей 30°", "strength", 32, "4 × 10", "Запас 1 повтор", 7),
    demoEntry("Жим гантелей 30°", "strength", 34, "4 × 8", "Новый рекорд", 0),
    demoEntry("Приседания со штангой", "strength", 105, "4 × 8", "Технично, без пояса", 0),
    demoEntry("Подтягивания широким хватом", "strength", 10, "4 × 8", "Полная амплитуда, +10 кг", 3),
    demoEntry("Пробежка в парке", "cardio", 3.5, "24 мин (пульс 142)", "Начало цикла", 35),
    demoEntry("Пробежка в парке", "cardio", 4.2, "27 мин (пульс 145)", "", 28),
    demoEntry("Пробежка в парке", "cardio", 4.0, "26 мин (пульс 144)", "Дождь, темп ровный", 21),
    demoEntry("Пробежка в парке", "cardio", 5.1, "31 мин (пульс 146)", "", 14),
    demoEntry("Пробежка в парке", "cardio", 5.8, "33 мин (пульс 147)", "", 7),
    demoEntry("Пробежка в парке", "cardio", 6.4, "32 мин (пульс 148)", "Ровный темп 5:01/км", 1),
  ];
}

export function getEntries() {
  const stored = loadJSON(KEY, null);
  if (stored !== null) return stored;
  const entries = demoEntries();
  saveJSON(KEY, entries);
  return entries;
}

export function addEntry(entry) {
  const entries = getEntries();
  const record = { ...entry, id: crypto.randomUUID(), is_demo: false };
  saveJSON(KEY, [record, ...entries]);
  return record;
}

export function removeEntry(id) {
  saveJSON(KEY, getEntries().filter((entry) => entry.id !== id));
}

export function removeDemoEntries() {
  saveJSON(KEY, getEntries().filter((entry) => !entry.is_demo));
}

/** Названия упражнений выбранного типа — для подсказок в форме и графике. */
export function uniqueNames(entries, kind) {
  return [...new Set(entries.filter((entry) => entry.kind === kind).map((entry) => entry.name))];
}
