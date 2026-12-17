/**
 * Знакомство в командном чате: тексты и детерминированный разбор ответа
 * пользователя с базовыми параметрами профиля (пол, возраст, рост, вес,
 * главная цель, уровень активности).
 *
 * Разбор не обращается к модели и работает офлайн: он рассчитан на формат
 * «ключ: значение» из подсказки, но понимает и свободную формулировку.
 */
import { ACTIVITY_LABELS, genderLabel } from "../store/profile.js";

export const ONBOARDING_INTRO =
  "Добро пожаловать в **AURA Fit**! Я командный чат: здесь AI-тренер и " +
  "AI-нутрициолог работают вместе — составляют единый план тренировок и " +
  "питания и при желании собирают корзину продуктов во **ВкусВилл**.";

export const ONBOARDING_REQUEST =
  "Чтобы рекомендации были точными, заполните базовые параметры профиля. " +
  "Напишите их одним сообщением, например:\n\n" +
  "Пол: мужской\n" +
  "Возраст: 30\n" +
  "Рост: 180\n" +
  "Вес: 75\n" +
  "Главная цель: набрать мышечную массу\n" +
  "Уровень активности: умеренный\n\n" +
  "Примечание: уровень активности — один из трёх вариантов (низкий, умеренный, высокий). " +
  "Выберите тот уровень, который лучше всего соответствует вашему образу жизни и среднему количеству шагов.";

const GENDER_PATTERNS = [
  {
    value: "male",
    re: /(?:^|[^\p{L}])(?:муж\p{L}*|парень|юноша|male)(?=$|[^\p{L}])/iu,
  },
  {
    value: "female",
    re: /(?:^|[^\p{L}])(?:жен\p{L}*|девушк\p{L}*|female)(?=$|[^\p{L}])/iu,
  },
];

const ACTIVITY_PATTERNS = [
  {
    value: "low",
    re: /(?:^|[^\p{L}])(?:низк\p{L}*|сидяч\p{L}*|минимальн\p{L}*|отсутству\p{L}*|редк\p{L}*)(?=$|[^\p{L}])/iu,
  },
  {
    value: "high",
    re: /(?:^|[^\p{L}])(?:высок\p{L}*|интенсивн\p{L}*|постоянн\p{L}*|ежедневн\p{L}*|спорт\p{L}*)(?=$|[^\p{L}])/iu,
  },
  {
    value: "mid",
    re: /(?:^|[^\p{L}])(?:средн\p{L}*|умеренн\p{L}*|периодич\p{L}*|иногда)(?=$|[^\p{L}])/iu,
  },
];

const GOAL_HINTS = [
  { re: /похуд|сброс|сжечь|жиросжиг/iu, value: "похудеть" },
  { re: /рельеф|сушк|определ\p{L}*\s+мышц/iu, value: "улучшить рельеф" },
  {
    re: /набрать|набор\s+масс|мышечн|гипертроф/iu,
    value: "набрать мышечную массу",
  },
  { re: /выносл|марафон|бег|кардио/iu, value: "развить выносливость" },
  { re: /поддерж|удерж|тонус|форму/iu, value: "поддерживать форму" },
];

function toNumber(value) {
  if (value == null) return null;
  const number = Number(String(value).replace(",", "."));
  return Number.isFinite(number) ? number : null;
}

function inRange(value, min, max) {
  return value != null && value >= min && value <= max;
}

function detectGender(text) {
  return GENDER_PATTERNS.find(({ re }) => re.test(text))?.value ?? null;
}

function detectActivity(text) {
  return ACTIVITY_PATTERNS.find(({ re }) => re.test(text))?.value ?? null;
}

function detectAge(text) {
  const patterns = [
    /возраст\p{L}*\s*[:\-–]?\s*(\d{1,3})/iu,
    /(\d{1,3})\s*(?:лет|год|года|г)\b/iu,
  ];
  for (const pattern of patterns) {
    const value = toNumber(text.match(pattern)?.[1]);
    if (inRange(value, 1, 120)) return Math.round(value);
  }
  return null;
}

function detectHeight(text) {
  const patterns = [
    /рост\p{L}*\s*[:\-–]?\s*(\d{2,3}(?:[.,]\d+)?)/iu,
    /(\d{2,3}(?:[.,]\d+)?)\s*(?:см|сантиметр\p{L}*)/iu,
  ];
  for (const pattern of patterns) {
    const value = toNumber(text.match(pattern)?.[1]);
    if (inRange(value, 100, 250)) return Math.round(value);
  }
  return null;
}

function detectWeight(text) {
  const patterns = [
    /вес\p{L}*\s*[:\-–]?\s*(\d{2,3}(?:[.,]\d+)?)/iu,
    /(\d{2,3}(?:[.,]\d+)?)\s*(?:кг|килограмм\p{L}*)/iu,
  ];
  for (const pattern of patterns) {
    const value = toNumber(text.match(pattern)?.[1]);
    if (inRange(value, 30, 300)) return Math.round(value * 10) / 10;
  }
  return null;
}

function detectGoal(text) {
  const patterns = [
    /(?:главная\s+)?цел\p{L}*\s*[:\-–]?\s*([^\n,;]+)/iu,
    /(?:хочу|хотел\p{L}*|нацелен\p{L}*)\s+([^\n,;]+)/iu,
  ];
  for (const pattern of patterns) {
    const value = text
      .match(pattern)?.[1]
      ?.trim()
      .replace(/[.!]+$/, "");
    if (value) return value;
  }
  return GOAL_HINTS.find(({ re }) => re.test(text))?.value ?? "";
}

/** Разбирает ответ пользователя в черновик профиля. */
export function parseProfileAnswer(raw) {
  const text = (raw ?? "").toString();
  return {
    gender: detectGender(text),
    age: detectAge(text),
    height: detectHeight(text),
    weight: detectWeight(text),
    goal: detectGoal(text),
    activity: detectActivity(text),
  };
}

/** Текст подтверждения распознанных данных (markdown). */
export function describeDraft(draft) {
  const rows = [
    `- Пол: ${genderLabel(draft.gender)}`,
    `- Возраст: ${draft.age} лет`,
    `- Рост: ${draft.height} см`,
    `- Вес: ${draft.weight} кг`,
    `- Главная цель: ${draft.goal}`,
    `- Уровень активности: ${(ACTIVITY_LABELS[draft.activity] ?? "").toLowerCase()}`,
  ];
  return (
    "Проверьте, пожалуйста, распознанные данные:\n\n" +
    `${rows.join("\n")}\n\n` +
    "Если всё верно, нажмите «Сохранить в профиль»."
  );
}

/** Текст запроса недостающих параметров. */
export function missingText(labels) {
  return `Не удалось распознать: ${labels.join(", ")}. Допишите их, пожалуйста, одним сообщением.`;
}
