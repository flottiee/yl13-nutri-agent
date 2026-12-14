/** Локальные настройки диалога и чтение данных старой версии для импорта. */

const PREFIX = "aura.";

// Область данных текущего пользователя. Пусто — неавторизованный режим;
// после входа становится id аккаунта, поэтому профиль, прогресс и последний
// открытый диалог у каждого аккаунта хранятся отдельно.
let scope = "";

export function setStorageScope(value) {
  scope = value ? String(value) : "";
}

export function loadJSON(key, fallback) {
  if (!scope) return fallback;
  try {
    const raw = localStorage.getItem(`${PREFIX}${scope}.${key}`);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

export function saveJSON(key, value) {
  if (scope) localStorage.setItem(`${PREFIX}${scope}.${key}`, JSON.stringify(value));
}
