/** Профиль пользователя. Данные хранятся только в localStorage браузера. */
import { loadJSON, saveJSON } from "../lib/storage.js";

const KEY = "profile";

export const WEEK_DAYS = [
  "Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье",
];

const DEMO_PROFILE = {
  name: "Алексей Ковалёв",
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
    { day: 1, title: "Lower Body A", description: "Присед, румынская тяга, выпады, пресс", status: "done" },
    { day: 3, title: "Кардио (Зона 2–3)", description: "Бег 6–7 км в ровном темпе", status: "done" },
    { day: 4, title: "Upper Body A", description: "Жим гантелей 30°, тяга верхнего блока, махи, трицепс", status: "done" },
    { day: 5, title: "Upper Body B", description: "Подтягивания, жим штанги лёжа, пресс", status: "planned" },
    { day: 6, title: "Full Body + Кор", description: "Тяга штанги в наклоне, жим ногами, подтягивания", status: "planned" },
  ],
};

export function getProfile() {
  return loadJSON(KEY, DEMO_PROFILE);
}

export function saveProfile(profile) {
  saveJSON(KEY, profile);
}

/** Граммы макронутриентов из калорий и процентов (4/4/9 ккал на грамм). */
export function macroGrams({ calories, proteinPct, fatPct, carbsPct }) {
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
  return profile.plan.find((row) => row.day === weekDay) ?? null;
}
