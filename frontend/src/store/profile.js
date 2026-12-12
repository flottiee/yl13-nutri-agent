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

const DEMO_PROFILE = {
  name: "Алексей Ковалёв",
  gender: "male",
  age: 29,
  height: 181,
  weight: 78.4,
  targetWeight: 74.0,
  goal: "Рекомпозиция и снижение процента жира до 12%",
  goalNote: "Срок по прогнозу AI: ~8 недель при текущем темпе.",
  calories: 2150,
  proteinPct: 32,
  fatPct: 28,
  carbsPct: 40,
  plan: [
    {
      day: 1,
      title: "Lower Body A",
      description: "Присед, румынская тяга, выпады, пресс",
      status: "done",
    },
    {
      day: 3,
      title: "Кардио (Зона 2–3)",
      description: "Бег 6–7 км в ровном темпе",
      status: "done",
    },
    {
      day: 4,
      title: "Upper Body A",
      description: "Жим гантелей 30°, тяга верхнего блока, махи, трицепс",
      status: "done",
    },
    {
      day: 5,
      title: "Upper Body B",
      description: "Подтягивания, жим штанги лёжа, пресс",
      status: "planned",
    },
    {
      day: 6,
      title: "Full Body + Кор",
      description: "Тяга штанги в наклоне, жим ногами, подтягивания",
      status: "planned",
    },
  ],
};

/**
 * Профиль нового аккаунта: только данные, введённые при регистрации.
 * КБЖУ и план тренировок появятся после согласования с AI-агентами.
 */
export function createProfile({ name, gender, height, weight, targetWeight }) {
  return {
    name,
    gender,
    age: null,
    height: Number(height),
    weight: Number(weight),
    targetWeight: Number(targetWeight),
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
  return loadJSON(KEY, DEMO_PROFILE);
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
