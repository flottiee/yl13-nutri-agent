/** Поля профиля и функции отображения. */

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

export function createProfile() {
  return {
    name: "",
    gender: null,
    age: null,
    height: null,
    weight: null,
    targetWeight: null,
    activity: null,
    medicalRestrictions: "",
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

export const ACTIVITY_LABELS = { low: "Низкий", mid: "Умеренный", high: "Высокий" };

/** Базовые параметры профиля, которые собирает знакомство в командном чате. */
export const ONBOARDING_FIELDS = [
  { key: "gender", label: "Пол" },
  { key: "age", label: "Возраст" },
  { key: "height", label: "Рост" },
  { key: "weight", label: "Вес" },
  { key: "goal", label: "Главная цель" },
  { key: "activity", label: "Уровень активности" },
];

/** Заполнены ли базовые параметры профиля. */
export function hasOnboardingProfile(profile) {
  return ONBOARDING_FIELDS.every(({ key }) => {
    const value = profile?.[key];
    return value != null && value !== "";
  });
}

/** Список незаполненных базовых полей с их подписями. */
export function missingOnboardingFields(profile) {
  return ONBOARDING_FIELDS.filter(({ key }) => {
    const value = profile?.[key];
    return value == null || value === "";
  });
}
