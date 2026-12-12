/** Экран «Главная»: назначение сервиса, возможности и фокус дня. */
import { Link, useNavigate } from "react-router-dom";

import { useApp } from "../AppContext.jsx";
import { useAuth } from "../auth/AuthContext.jsx";
import { usePageTitle } from "../lib/usePageTitle.js";
import {
  hasNutrition,
  hasPlan,
  macroGrams,
  todayPlanEntry,
} from "../store/profile.js";
import { formatNumber, formatWeight } from "../lib/format.js";
import { Icon, ICONS } from "../ui/Icons.jsx";

function heroVisual(profile) {
  const nutritionReady = hasNutrition(profile);
  const planReady = hasPlan(profile);
  const grams = nutritionReady ? macroGrams(profile) : null;
  const plan = planReady ? todayPlanEntry(profile) : null;
  const weight = (value) =>
    value != null && Number.isFinite(Number(value)) ? formatWeight(value) : "—";

  return (
    <div className="hero-visual">
      <div className="label">Ваш фокус сегодня</div>
      <div>
        <div className="hero-line">Текущий вес / Цель</div>
        <div className="hero-value tabular">
          {weight(profile.weight)} → {weight(profile.targetWeight)}
        </div>
      </div>
      <div className="hero-divider" />
      <div>
        <div className="hero-line">Ориентир КБЖУ</div>
        {nutritionReady ? (
          <>
            <div className="hero-value-sm tabular">
              {formatNumber(profile.calories)} ккал · Б{profile.proteinPct} / Ж
              {profile.fatPct} / У{profile.carbsPct}
            </div>
            <div className="hero-line">
              ≈ {grams.protein} / {grams.fat} / {grams.carbs} г
            </div>
          </>
        ) : (
          <div className="hero-line">
            Появится после согласования с нутрициологом
          </div>
        )}
      </div>
      <div className="hero-divider" />
      <div>
        <div className="hero-line">По плану сегодня</div>
        <div className="hero-plan">
          {plan
            ? plan.title
            : planReady
              ? "План на сегодня не задан — добавьте его в профиле"
              : "Появится после согласования с тренером"}
        </div>
      </div>
    </div>
  );
}

function featureCard(icon, iconStyle, title, text, route, navigate) {
  return (
    <div
      className="card feature-card"
      role="button"
      tabIndex={0}
      onClick={() => navigate(route)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") navigate(route);
      }}
    >
      <div className="feature-icon" style={iconStyle}>
        <Icon paths={icon} size={20} />
      </div>
      <div className="feature-title">{title}</div>
      <p className="feature-text">{text}</p>
    </div>
  );
}

export default function Home() {
  usePageTitle("Главная");
  const navigate = useNavigate();
  const { profile } = useApp();
  const { isAuthenticated } = useAuth();

  return (
    <div className="screen">
      {!isAuthenticated && (
        <div className="card guest-banner">
          <div>
            <div className="guest-banner-title">
              Войдите, чтобы открыть все разделы
            </div>
            <p className="guest-banner-text">
              Чаты с AI-тренером и нутрициологом, трекинг прогресса и профиль
              доступны после входа в аккаунт.
            </p>
          </div>
          <Link className="btn btn-primary" to="/login">
            Войти или создать аккаунт
          </Link>
        </div>
      )}
      <div className="hero-card">
        <div>
          <div className="hero-tag">
            <span className="dot" style={{ color: "var(--nutri)" }} />
            AI-Нутрициолог + Персональный Тренер
          </div>
          <h1 className="hero-title">
            Умное ведение формы и питания без рутины
          </h1>
          <p className="hero-desc">
            AURA Fit объединяет двух специализированных AI-наставников в одном
            минималистичном пространстве. Сервис создан, чтобы вы достигали
            спортивной цели системно: получали точные планы тренировок,{" "}
            фиксировали реальный прогресс и держали баланс питания — без
            утомительного взвешивания каждого блюда.
          </p>
          <div className="hero-actions">
            <button
              className="btn btn-primary"
              onClick={() => navigate("/trainer")}
            >
              Написать тренеру
            </button>
            <button
              className="btn btn-outline"
              onClick={() => navigate("/nutri")}
            >
              Спросить нутрициолога
            </button>
          </div>
        </div>
        {heroVisual(profile)}
      </div>

      <div>
        <div
          style={{
            marginBottom: 14,
            display: "flex",
            justifyContent: "space-between",
            alignItems: "baseline",
            flexWrap: "wrap",
            gap: 8,
          }}
        >
          <h2 className="section-title">Возможности платформы</h2>
          <span className="state-note">
            Нажмите на карточку, чтобы перейти в раздел
          </span>
        </div>
        <div className="grid-2" style={{ marginBottom: 24 }}>
          {featureCard(
            ICONS.trainer,
            { background: "var(--trainer-soft)", color: "var(--trainer)" },
            "Отдельный чат с AI-тренером",
            "Подбирает упражнения под ваше оборудование, корректирует рабочие веса на основе прошлых тренировок, " +
              "отвечает по технике и адаптирует нагрузку под самочувствие.",
            "/trainer",
            navigate,
          )}
          {featureCard(
            ICONS.nutri,
            { background: "var(--nutri-soft)", color: "var(--nutri)" },
            "Отдельный чат с AI-нутрициологом",
            "Помогает выстроить здоровый рацион и выбрать блюда в кафе или дома. Вы ориентируетесь на целевое " +
              "соотношение КБЖУ без необходимости записывать каждый перекус.",
            "/nutri",
            navigate,
          )}
          {featureCard(
            ICONS.chart,
            null,
            "Трекинг прогресса тренировок",
            "Чистый журнал силовых и кардио-результатов: фиксируйте взятый вес, количество повторений или " +
              "пройденную дистанцию бега и наблюдайте рост на минималистичных графиках.",
            "/progress",
            navigate,
          )}
          {featureCard(
            ICONS.user,
            null,
            "Профиль цели и баланса КБЖУ",
            "Все ключевые ориентиры в одном месте: текущий вес, ваша главная цель, актуальная программа " +
              "тренировок по дням и персональная пропорция белков, жиров и углеводов.",
            "/profile",
            navigate,
          )}
        </div>
      </div>

      <div className="card">
        <div className="label" style={{ marginBottom: 16 }}>
          Как устроена работа в сервисе
        </div>
        <div className="grid-3">
          <div>
            <div className="step-num">1</div>
            <div className="step-title">Задайте цель в профиле</div>
            <p className="step-text">
              Укажите текущий вес и желаемый результат — сервис рассчитает
              ориентир КБЖУ и план недели.
            </p>
          </div>
          <div>
            <div className="step-num">2</div>
            <div className="step-title">Советуйтесь с AI-экспертами</div>
            <p className="step-text">
              У тренера и нутрициолога отдельные чаты: задавайте вопросы о
              тренировках и рационе в подходящем разделе.
            </p>
          </div>
          <div>
            <div className="step-num">3</div>
            <div className="step-title">Фиксируйте результаты</div>
            <p className="step-text">
              Записывайте веса, повторы и километры во вкладке «Прогресс», чтобы
              видеть динамику и растить нагрузку.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
