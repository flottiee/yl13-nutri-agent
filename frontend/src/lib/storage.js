/** Хранилище профиля и дневника тренировок (localStorage). */

const PREFIX = "aura.";

export function loadJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(PREFIX + key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

export function saveJSON(key, value) {
  localStorage.setItem(PREFIX + key, JSON.stringify(value));
}
