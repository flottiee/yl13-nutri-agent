import { ICONS } from "../ui/Icons.jsx";

export const JOINT_PLAN_REQUEST =
  "Составь согласованный план тренировок и рацион на неделю по моему профилю. " +
  "Распиши занятия по дням, с разминкой, упражнениями, подходами, повторениями или временем, " +
  "отдыхом и прогрессией. Согласуй питание с днями нагрузки.";

export const PERSONAS = {
  combined: {
    key: "combined",
    agentName: "Coach AI и Nutri AI",
    screenTitle: "AURA Chat",
    subtitle: "Тренировки и питание в одном плане",
    tagline: "Тренер и нутрициолог",
    icon: ICONS.sparkle,
    defaultTitle: "Тренировки и питание",
    placeholder: "Спросите о тренировках и питании…",
    welcome: "Опишите цель или задайте вопрос. Я подключу нужного специалиста.",
    quickPrompts: [
      { label: "План на неделю", prompt: JOINT_PLAN_REQUEST },
      { label: "Тренировка дома", prompt: "Предложи тренировку дома на 25 минут." },
      { label: "Рацион на неделю", prompt: "Рацион на неделю" },
    ],
  },
};
