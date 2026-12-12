/** Хранилище профиля и дневника тренировок (localStorage). */

const PREFIX = "aura.";

// Область данных текущего пользователя. Пусто — неавторизованный режим;
// после входа становится id аккаунта, поэтому профиль, прогресс и последний
// открытый диалог у каждого аккаунта хранятся отдельно.
let scope = "";

export function setStorageScope(value) {
  scope = value ? String(value) : "";
}

function scopedKey(key) {
  return scope ? `${scope}.${key}` : key;
}

export function loadJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(PREFIX + scopedKey(key));
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

export function saveJSON(key, value) {
  localStorage.setItem(PREFIX + scopedKey(key), JSON.stringify(value));
}
