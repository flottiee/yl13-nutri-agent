import assert from "node:assert/strict";
import test from "node:test";
import { parseProfileAnswer } from "./profileOnboarding.js";
import { missingOnboardingFields } from "../store/profile.js";

const expected = { gender: "male", age: 23, height: 194, weight: 89, goal: "накачать спину", activity: "mid" };

for (const [format, input] of [
  ["named", "Пол: мужской, возраст: 23, рост: 194, вес: 89, цель: накачать спину, активность: умеренная"],
  ["positional", "мужской, 23, 194, 89, накачать спину, умеренный"],
  ["natural", "Я мужчина, мне 23 года, мой рост 194 см, вешу 89 кг, хочу накачать спину, тренируюсь умеренно"],
]) {
  test(format, () => assert.deepEqual(parseProfileAnswer(input), expected));
}

test("short answers use only the remaining fields, in prompt order", () => {
  const draft = { ...parseProfileAnswer("Пол: мужской, вес: 89"), height: 194 };
  const missing = missingOnboardingFields(draft);
  assert.deepEqual(missing.map(({ key }) => key), ["age", "goal", "activity"]);
  const answer = parseProfileAnswer("23, накачать спину, умеренный", missing);
  assert.deepEqual({ ...draft, ...answer }, expected);
  assert.deepEqual(parseProfileAnswer("23", [{ key: "age" }]), { age: 23 });
});

test("invalid or conflicting values cannot overwrite known data", () => {
  assert.deepEqual(parseProfileAnswer("возраст: 23 или 24 года; рост: 999; вес: -89 кг; вес: 90"), {});
  assert.deepEqual(parseProfileAnswer("возраст: 23, возраст: 24"), {});
  assert.deepEqual(parseProfileAnswer("вес: 89,5 кг, цель: накачать спину"), { weight: 89.5, goal: "накачать спину" });
  assert.deepEqual(parseProfileAnswer("мужской, 123, 194, 89, накачать спину, умеренный"),
                   { gender: "male", height: 194, weight: 89, goal: "накачать спину", activity: "mid" });
  assert.deepEqual(parseProfileAnswer("23 или 24 года", [{ key: "age" }]), {});
  assert.deepEqual(parseProfileAnswer("89", [{ key: "goal" }]), {});
});
