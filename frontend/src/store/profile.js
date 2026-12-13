/** Профиль пользователя. Данные хранятся только в localStorage браузера. */
import { loadJSON, saveJSON } from "../lib/storage.js";

const KEY = "profile";

export const WEEK_DAYS = [
  "Понедельник",
  "Вторник",
  "Среда",
  "Четверг",
  "Пятница",
  "Суббота",
  "Воскресенье",
];

export const GENDERS = [
  { value: "male", label: "Мужской" },
  { value: "female", label: "Женский" },
];

export function genderLabel(value) {
  return GENDERS.find((item) => item.value === value)?.label ?? "Не указан";
}

export function createProfile({ name, gender, height, weight, targetWeight }) {
  return {
    name,
    gender,
    age: null,
    height: height ? Number(height) : null,
    weight: weight ? Number(weight) : null,
    targetWeight: targetWeight ? Number(targetWeight) : null,
    goal: "",
    goalNote: "",
    calories: null,
    proteinPct: null,
    fatPct: null,
    carbsPct: null,
    plan: [],
  };
}

/** Есть ли согласованный с нутрициологом ориентир КБЖУ. */
export function hasNutrition(profile) {
  return (
    profile.calories != null &&
    profile.proteinPct != null &&
    profile.fatPct != null &&
    profile.carbsPct != null
  );
}

/** Есть ли согласованный с тренером план тренировок. */
export function hasPlan(profile) {
  return Array.isArray(profile.plan) && profile.plan.length > 0;
}

export function getProfile() {
  return loadJSON(KEY, createProfile({ name: "" }));
}

export function saveProfile(profile) {
  saveJSON(KEY, profile);
}

/** Граммы макронутриентов из калорий и процентов (4/4/9 ккал на грамм). */
export function macroGrams({ calories, proteinPct, fatPct, carbsPct }) {
  const values = [calories, proteinPct, fatPct, carbsPct].map(Number);
  if (values.some((value) => !Number.isFinite(value))) {
    return { protein: 0, fat: 0, carbs: 0 };
  }
  return {
    protein: Math.round((calories * proteinPct) / 100 / 4),
    fat: Math.round((calories * fatPct) / 100 / 9),
    carbs: Math.round((calories * carbsPct) / 100 / 4),
  };
}

/** Запись плана на сегодняшний день недели (1 = понедельник). */
export function todayPlanEntry(profile) {
  const jsDay = new Date().getDay();
  const weekDay = jsDay === 0 ? 7 : jsDay;
  return (profile.plan ?? []).find((row) => row.day === weekDay) ?? null;
}
