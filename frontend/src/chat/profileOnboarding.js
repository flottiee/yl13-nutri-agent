/**
 * Знакомство в командном чате: тексты и детерминированный разбор ответа
 * пользователя с базовыми параметрами профиля (пол, возраст, рост, вес,
 * главная цель, уровень активности).
 *
 * Разбор не обращается к модели и работает офлайн: он рассчитан на формат
 * «ключ: значение» из подсказки, но понимает и свободную формулировку.
 */
import { ACTIVITY_LABELS, genderLabel, ONBOARDING_FIELDS } from "../store/profile.js";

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

const LABELS = /(?:^|[^\p{L}])((?:главная\s+)?цель|(?:уровень\s+)?активност[ьи]|пол|возраст|рост|вес)(?!\p{L})\s*[:=—–-]?\s*/giu;
const LABEL_KEYS = { пол: "gender", возраст: "age", рост: "height", вес: "weight" };
const LIMITS = { age: [1, 120], height: [100, 250], weight: [30, 300] };
const NUMBERS = {
  age: /^(\d+)(?:\s*(?:лет|года?|г))?$/iu,
  height: /^(\d+(?:[.,]\d+)?)(?:\s*(?:см|сантиметр\p{L}*))?$/iu,
  weight: /^(\d+(?:[.,]\d+)?)(?:\s*(?:кг|килограмм\p{L}*))?$/iu,
};

function fieldValue(key, raw) {
  const value = raw.trim().replace(/[.!?]+$/, "");
  if (Object.hasOwn(LIMITS, key)) {
    const match = NUMBERS[key].exec(value);
    if (!match) return null;
    const number = Number(match[1].replace(",", "."));
    const [min, max] = LIMITS[key];
    return number >= min && number <= max ? number : null;
  }
  if (key === "gender") {
    if (/^(?:я\s+)?(?:мужской|мужчина|парень|юноша|male)$/iu.test(value)) return "male";
    if (/^(?:я\s+)?(?:женский|женщина|девушка|female)$/iu.test(value)) return "female";
    return null;
  }
  if (key === "activity") {
    if (/^(?:низк\p{L}*|сидяч\p{L}*|low)$/iu.test(value)) return "low";
    if (/^(?:(?:средн|умеренн)\p{L}*|mid)$/iu.test(value)) return "mid";
    if (/^(?:высок\p{L}*|интенсивн\p{L}*|high)$/iu.test(value)) return "high";
    return null;
  }
  return value.length <= 300 && /\p{L}/u.test(value) &&
    !/(?:^|\s)(?:или|либо|не знаю|не уверен\p{L}*)(?=$|\s)/iu.test(value) ? value : null;
}

/** Bare values use only the order of the fields requested in the current turn. */
export function parseProfileAnswer(raw, requested = ONBOARDING_FIELDS) {
  const text = String(raw ?? "").trim();
  const values = text.split(/,(?!\d+\s*(?:кг|см)(?!\p{L}))/u).map((part) => part.trim());
  const labels = [...text.matchAll(LABELS)];
  if (labels.length === 0 && values.length === requested.length && requested.length > 0) {
    const parsed = requested.map(({ key }, index) => [key, fieldValue(key, values[index])]);
    const scalarList = requested.every(({ key }, index) => {
      if (key === "goal") return true;
      if (parsed[index][1] !== null || values[index] === "") return true;
      return Object.hasOwn(NUMBERS, key) && NUMBERS[key].test(values[index]);
    });
    const isolatedGoal = requested.length === 1 && requested[0].key === "goal";
    if (scalarList && (!isolatedGoal || !/[\d;?!]|\n/u.test(text))) {
      return Object.fromEntries(parsed.filter(([, value]) => value !== null));
    }
  }

  const candidates = new Map();
  function add(key, rawValue) {
    const value = fieldValue(key, rawValue);
    if (!candidates.has(key)) candidates.set(key, new Set());
    candidates.get(key).add(value);
  }
  for (const [index, label] of labels.entries()) {
    const name = label[1].toLowerCase();
    const key = LABEL_KEYS[name] ?? (name.includes("цель") ? "goal" : "activity");
    const tail = text.slice(label.index + label[0].length, labels[index + 1]?.index);
    const separator = key === "height" || key === "weight" ? /[;\n]|,(?!\d)/u : /[,;\n]/u;
    const value = tail.split(separator)[0].trim();
    add(key, value);
  }

  for (const clause of text.split(/[;\n]|,(?!\d)/u)) {
    const part = clause.trim();
    if (/(?:^|\s)(?:или|либо|не уверен\p{L}*)(?=$|\s)/iu.test(part)) continue;
    const natural = [
      ["age", /(?<![\d.,-])(?:мне\s+)?(\d+\s*(?:лет|года?))(?!\p{L})/giu],
      ["height", /(?<![\d.,-])(\d+(?:[.,]\d+)?\s*см)(?!\p{L})/giu],
      ["weight", /(?:^|\s)(?:я\s+)?вешу\s+(\d+(?:[.,]\d+)?\s*кг)(?!\p{L})/giu],
      ["goal", /(?:^|\s)(?:я\s+)?хочу\s+(.+)$/giu],
      ["activity", /(?:^|\s)(?:двигаюсь|тренируюсь)\s+(умеренно|интенсивно)$/giu],
    ];
    for (const [key, pattern] of natural) {
      if (!requested.some((field) => field.key === key)) continue;
      for (const match of part.matchAll(pattern)) add(key, match[1]);
    }
    for (const key of ["gender", "activity", "weight"]) {
      if (!requested.some((field) => field.key === key)) continue;
      if (key === "weight" && !/кг|килограмм/iu.test(part)) continue;
      if (fieldValue(key, part) !== null) add(key, part);
    }
  }
  return Object.fromEntries([...candidates].flatMap(([key, values]) => {
    const [value] = values;
    return values.size === 1 && value !== null ? [[key, value]] : [];
  }));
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
