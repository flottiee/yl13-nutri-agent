/**
 * Анимированное введение в сервис: короткий тур по разделам AURA Fit.
 * Открывается с баннера на главной и закрывается кнопкой «Готово»/«Пропустить»
 * (или клавишей Escape).
 */
import { useEffect, useState } from "react";

import { Icon, ICONS } from "../ui/Icons.jsx";

const STEPS = [
  {
    icon: ICONS.sparkle,
    accent: "trainer",
    label: "Знакомство",
    title: "AURA Fit — форма и питание без рутины",
    text: "Два AI-наставника и покупки во ВкусВилл в одном приложении.",
  },
  {
    icon: ICONS.sparkle,
    accent: "trainer",
    label: "AURA Chat",
    title: "Тренер и нутрициолог работают вместе",
    text: "Опишите цель в командном чате — получите совместный план тренировок и рациона.",
  },
  {
    icon: ICONS.cart,
    accent: "nutri",
    label: "ВкусВилл",
    title: "Список покупок собирается сам",
    text: "AI подбирает продукты и граммовки, а сервис формирует готовую корзину со ссылкой.",
  },
  {
    icon: ICONS.trainer,
    accent: "trainer",
    label: "AI-агенты",
    title: "Один чат для тренировок и питания",
    text: "AURA Chat сам направит вопрос тренеру, нутрициологу или обоим специалистам.",
  },
  {
    icon: ICONS.chart,
    accent: "nutri",
    label: "Прогресс и профиль",
    title: "Держите результат под контролем",
    text: "Фиксируйте тренировки в журнале, а цель, вес и ориентир КБЖУ — в профиле.",
  },
];

export default function Onboarding({ onClose }) {
  const [step, setStep] = useState(0);
  const total = STEPS.length;
  const current = STEPS[step];
  const isLast = step === total - 1;

  useEffect(() => {
    function onKey(event) {
      if (event.key === "Escape") onClose();
      if (event.key === "ArrowRight")
        setStep((value) => Math.min(value + 1, total - 1));
      if (event.key === "ArrowLeft") setStep((value) => Math.max(value - 1, 0));
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, total]);

  return (
    <div
      className="onboarding-overlay"
      role="dialog"
      aria-modal="true"
      aria-label="Знакомство с сервисом"
    >
      <div className="onboarding-card">
        <div className="onboarding-progress">
          {STEPS.map((_, index) => (
            <span
              key={index}
              className={`onboarding-dot${index <= step ? " active" : ""}`}
            />
          ))}
        </div>

        <div className="onboarding-stage" key={step}>
          <div className={`onboarding-icon accent-${current.accent}`}>
            <Icon paths={current.icon} size={30} />
          </div>
          <div className="onboarding-label">{current.label}</div>
          <h2 className="onboarding-title">{current.title}</h2>
          <p className="onboarding-text">{current.text}</p>
        </div>

        <div className="onboarding-actions">
          <button
            className="btn btn-outline btn-sm"
            type="button"
            onClick={onClose}
          >
            Пропустить
          </button>
          <div className="onboarding-nav">
            {step > 0 && (
              <button
                className="btn btn-outline"
                type="button"
                onClick={() => setStep((value) => value - 1)}
              >
                Назад
              </button>
            )}
            {isLast ? (
              <button
                className="btn btn-primary"
                type="button"
                onClick={onClose}
              >
                Готово
              </button>
            ) : (
              <button
                className="btn btn-primary"
                type="button"
                onClick={() => setStep((value) => value + 1)}
              >
                Далее
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
