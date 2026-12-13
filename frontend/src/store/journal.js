/**
 * Дневник тренировок (экран «Прогресс»).
 * Backend пока не хранит прогресс — данные живут в localStorage браузера.
 * Журнал пуст, пока пользователь сам не добавит свои записи и результаты.
 */
import { loadJSON, saveJSON } from "../lib/storage.js";

const KEY = "journal";

export function getEntries() {
  return loadJSON(KEY, []);
}

export function addEntry(entry) {
  const entries = getEntries();
  const record = { ...entry, id: crypto.randomUUID() };
  saveJSON(KEY, [record, ...entries]);
  return record;
}

export function removeEntry(id) {
  saveJSON(
    KEY,
    getEntries().filter((entry) => entry.id !== id),
  );
}

/** Названия упражнений выбранного типа — для подсказок в форме и графике. */
export function uniqueNames(entries, kind) {
  return [
    ...new Set(
      entries.filter((entry) => entry.kind === kind).map((entry) => entry.name),
    ),
  ];
}
