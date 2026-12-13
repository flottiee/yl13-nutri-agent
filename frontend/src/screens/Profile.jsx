/**
 * Экран «Профиль»: параметры, цель, КБЖУ и план недели.
 * Параметры и цель хранятся в localStorage браузера. КБЖУ и план тренировок
 * появляются только после согласования с AI-агентами, поэтому до этого
 * показаны заглушки с переходом в соответствующий чат.
 */
import { useState } from "react";
import { Link } from "react-router-dom";

import { useApp } from "../AppContext.jsx";
import { usePageTitle } from "../lib/usePageTitle.js";
import { useToast } from "../ui/Toast.jsx";
import {
  GENDERS,
  WEEK_DAYS,
  genderLabel,
  hasNutrition,
  hasPlan,
  macroGrams,
  todayPlanEntry,
} from "../store/profile.js";
import { Icon, ICONS } from "../ui/Icons.jsx";

const PLAN_STATUSES = {
  planned: { label: "Запланирована", color: "var(--text-light)" },
  done: { label: "Выполнена", color: "var(--nutri)" },
};

function weightValue(value) {
  return value != null && Number.isFinite(Number(value))
    ? Number(value).toFixed(1)
    : "—";
}

export default function Profile() {
  usePageTitle("Профиль");
  const [editing, setEditing] = useState(false);
  const { saveProfile } = useApp();
  const { toastSuccess, toastError } = useToast();

  if (editing) {
    return (
      <ProfileEdit
        onCancel={() => setEditing(false)}
        onSaved={() => {
          setEditing(false);
          toastSuccess("Профиль сохранён");
        }}
        onError={toastError}
        saveProfile={saveProfile}
      />
    );
  }
  return <ProfileView onEdit={() => setEditing(true)} />;
}

function ProfileView({ onEdit }) {
  const { profile } = useApp();
  const nutritionReady = hasNutrition(profile);
  const planReady = hasPlan(profile);
  const grams = nutritionReady ? macroGrams(profile) : null;
  const todayPlan = planReady ? todayPlanEntry(profile) : null;

  const metaParts = [
    genderLabel(profile.gender),
    profile.age != null ? `${profile.age} лет` : null,
    profile.height != null ? `Рост ${profile.height} см` : null,
  ].filter(Boolean);

  return (
    <div className="screen">
      <div className="page-header">
        <div>
          <h1 className="page-title">Личный профиль</h1>
          <p className="page-subtitle">
            Ваши параметры и цель; КБЖУ и план тренировок согласуются с
            AI-агентами
          </p>
        </div>
        <button className="btn btn-outline" type="button" onClick={onEdit}>
          Редактировать параметры
        </button>
      </div>

      <div className="grid-2" style={{ marginBottom: 20 }}>
        <div className="card">
          <div className="profile-head">
            <div className="avatar profile-avatar">
              {initialsOf(profile.name)}
            </div>
            <div>
              <h2 className="profile-name">{profile.name || "Без имени"}</h2>
              <p className="profile-meta">{metaParts.join(" · ")}</p>
            </div>
          </div>
          <div className="grid-2" style={{ gap: 12 }}>
            <div className="mini-metric">
              <div className="label">Текущий вес</div>
              <div className="metric-val tabular" style={{ fontSize: 26 }}>
                {weightValue(profile.weight)}{" "}
                <span className="metric-unit">кг</span>
              </div>
            </div>
            <div className="mini-metric">
              <div className="label">Целевой вес</div>
              <div
                className="metric-val tabular"
                style={{ fontSize: 26, color: "var(--nutri)" }}
              >
                {weightValue(profile.targetWeight)}{" "}
                <span className="metric-unit">кг</span>
              </div>
            </div>
          </div>
          <div
            style={{
              marginTop: 20,
              paddingTop: 18,
              borderTop: "1px solid var(--border)",
            }}
          >
            <div className="label">Главная цель</div>
            <div className="goal-title">{profile.goal || "Не задана"}</div>
            {profile.goalNote ? (
              <p className="goal-note">{profile.goalNote}</p>
            ) : null}
          </div>
        </div>

        {nutritionReady ? (
          <div className="card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "flex-start",
                flexWrap: "wrap",
                gap: 10,
              }}
            >
              <div>
                <div className="label">Целевое соотношение КБЖУ</div>
                <div className="metric-val tabular" style={{ fontSize: 28 }}>
                  {profile.calories}{" "}
                  <span className="metric-unit">ккал / день</span>
                </div>
              </div>
              <span className="agent-pill pill-nutri">Ориентир</span>
            </div>
            <p className="goal-note">
              Рекомендуемая пропорция макронутриентов под вашу цель. Вносить
              каждый приём пищи не нужно.
            </p>
            <div className="macro-bar">
              <div
                className="macro-p"
                style={{ width: `${profile.proteinPct}%` }}
                title={`Белки ${profile.proteinPct}%`}
              />
              <div
                className="macro-f"
                style={{ width: `${profile.fatPct}%` }}
                title={`Жиры ${profile.fatPct}%`}
              />
              <div
                className="macro-c"
                style={{ width: `${profile.carbsPct}%` }}
                title={`Углеводы ${profile.carbsPct}%`}
              />
            </div>
            <div className="macro-legend">
              <div className="macro-item">
                <div className="macro-name">
                  <span
                    className="macro-dot"
                    style={{ background: "var(--text)" }}
                  />
                  Белки
                </div>
                <div className="macro-value tabular">
                  {profile.proteinPct}%{" "}
                  <span className="macro-grams">· {grams.protein} г</span>
                </div>
              </div>
              <div className="macro-item">
                <div className="macro-name">
                  <span
                    className="macro-dot"
                    style={{ background: "var(--text-light)" }}
                  />
                  Жиры
                </div>
                <div className="macro-value tabular">
                  {profile.fatPct}%{" "}
                  <span className="macro-grams">· {grams.fat} г</span>
                </div>
              </div>
              <div className="macro-item">
                <div className="macro-name">
                  <span
                    className="macro-dot"
                    style={{ background: "var(--nutri)" }}
                  />
                  Углеводы
                </div>
                <div className="macro-value tabular">
                  {profile.carbsPct}%{" "}
                  <span className="macro-grams">· {grams.carbs} г</span>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <div className="card">
            <div className="label">Целевое соотношение КБЖУ</div>
            <div className="profile-placeholder">
              <p>
                Ориентир КБЖУ ещё не согласован. Он появится здесь после
                обсуждения с AI-нутрициологом.
              </p>
              <Link className="btn btn-outline btn-sm" to="/nutri">
                <Icon paths={ICONS.nutri} size={14} /> Спросить нутрициолога
              </Link>
            </div>
          </div>
        )}
      </div>

      <div className="card" style={{ marginTop: 20 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 10,
            marginBottom: 12,
          }}
        >
          <div>
            <div className="label">Текущая программа тренировок</div>
            <h3 className="section-title" style={{ marginTop: 4 }}>
              План недели
            </h3>
          </div>
          {planReady ? (
            <span className="state-note">
              Данные хранятся локально в браузере
            </span>
          ) : null}
        </div>
        {planReady ? (
          profile.plan.map((row, index) => (
            <PlanRow row={row} isToday={row === todayPlan} key={index} />
          ))
        ) : (
          <div className="profile-placeholder">
            <p>
              План тренировок ещё не согласован. Он появится здесь после
              обсуждения с AI-тренером.
            </p>
            <Link className="btn btn-outline btn-sm" to="/trainer">
              <Icon paths={ICONS.trainer} size={14} /> Спросить тренера
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}

function initialsOf(name) {
  return (
    String(name || "?")
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? "")
      .join("") || "?"
  );
}

function PlanRow({ row, isToday }) {
  const status = PLAN_STATUSES[row.status] ?? PLAN_STATUSES.planned;
  return (
    <div className={`plan-row${isToday ? " today" : ""}`}>
      <div>
        <div
          className="plan-day"
          style={isToday ? { color: "var(--trainer)" } : undefined}
        >
          {WEEK_DAYS[row.day - 1]} · {row.title}
          {isToday ? " (Сегодня)" : ""}
        </div>
        <div className="plan-desc">{row.description}</div>
      </div>
      <span className="plan-status" style={{ color: status.color }}>
        {status.label}
      </span>
    </div>
  );
}

// ── Режим редактирования ─────────────────────────────────────

function ProfileEdit({ onCancel, onSaved, onError, saveProfile }) {
  const { profile } = useApp();
  const nutritionReady = hasNutrition(profile);
  const planReady = hasPlan(profile);

  const [form, setForm] = useState({
    name: profile.name ?? "",
    gender: profile.gender ?? "male",
    age: profile.age ?? "",
    height: profile.height ?? "",
    weight: profile.weight ?? "",
    targetWeight: profile.targetWeight ?? "",
    goal: profile.goal ?? "",
    goalNote: profile.goalNote ?? "",
    calories: profile.calories ?? "",
    proteinPct: profile.proteinPct ?? "",
    fatPct: profile.fatPct ?? "",
    carbsPct: profile.carbsPct ?? "",
  });
  const [plan, setPlan] = useState(
    (profile.plan ?? []).map((row) => ({ ...row })),
  );
  const [error, setError] = useState(null);

  const setField = (name) => (event) => {
    const value = event.target.value;
    setForm((current) => ({ ...current, [name]: value }));
  };

  const setPlanRow = (index, name, value) => {
    setPlan((rows) =>
      rows.map((row, i) => (i === index ? { ...row, [name]: value } : row)),
    );
  };

  function submit(event) {
    event.preventDefault();

    if (!form.name.trim()) {
      setError("Укажите имя.");
      return;
    }

    const next = {
      name: form.name.trim(),
      gender: form.gender,
      age: form.age === "" ? null : Number(form.age),
      height: form.height === "" ? null : Number(form.height),
      weight: form.weight === "" ? null : Number(form.weight),
      targetWeight: form.targetWeight === "" ? null : Number(form.targetWeight),
      goal: form.goal.trim(),
      goalNote: form.goalNote.trim(),
    };

    // КБЖУ редактируется только если уже согласован с нутрициологом.
    if (nutritionReady) {
      const pcts = [
        Number(form.proteinPct),
        Number(form.fatPct),
        Number(form.carbsPct),
      ];
      if (
        pcts.some((value) => !Number.isFinite(value) || value < 0) ||
        pcts.reduce((sum, v) => sum + v, 0) !== 100
      ) {
        setError(
          `Сумма процентов Б/Ж/У должна равняться 100 (сейчас: ${pcts.reduce((sum, v) => sum + v, 0)}).`,
        );
        return;
      }
      next.calories = Number(form.calories) || profile.calories;
      next.proteinPct = pcts[0];
      next.fatPct = pcts[1];
      next.carbsPct = pcts[2];
    } else {
      next.calories = null;
      next.proteinPct = null;
      next.fatPct = null;
      next.carbsPct = null;
    }

    // План редактируется только если уже согласован с тренером.
    next.plan = planReady
      ? plan
          .filter((row) => row.title)
          .map((row) => ({
            day: Number(row.day),
            title: String(row.title).trim(),
            description: String(row.description).trim(),
            status: row.status,
          }))
      : (profile.plan ?? []);

    try {
      saveProfile(next);
      onSaved();
    } catch (err) {
      onError(err);
    }
  }

  return (
    <div className="screen">
      <form className="card" onSubmit={submit}>
        <div className="page-header" style={{ marginBottom: 20 }}>
          <div>
            <h1 className="page-title">Редактирование профиля</h1>
            <p className="page-subtitle">
              Данные хранятся локально в вашем браузере
            </p>
          </div>
        </div>

        <div className="form-row">
          <div className="field">
            <label className="field-label">Имя</label>
            <input
              className="input"
              type="text"
              maxLength={80}
              value={form.name}
              onChange={setField("name")}
            />
          </div>
          <div className="field">
            <label className="field-label">Пол</label>
            <select
              className="select"
              value={form.gender}
              onChange={setField("gender")}
            >
              {GENDERS.map((option) => (
                <option value={option.value} key={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div style={{ height: 14 }} />
        <div className="form-row">
          <div className="field">
            <label className="field-label">Возраст, лет</label>
            <input
              className="input"
              type="number"
              min="10"
              max="100"
              value={form.age}
              onChange={setField("age")}
            />
          </div>
          <div className="field">
            <label className="field-label">Рост, см</label>
            <input
              className="input"
              type="number"
              min="100"
              max="250"
              value={form.height}
              onChange={setField("height")}
            />
          </div>
        </div>
        <div style={{ height: 14 }} />
        <div className="form-row">
          <div className="field">
            <label className="field-label">Текущий вес, кг</label>
            <input
              className="input"
              type="number"
              step="0.1"
              min="30"
              max="300"
              value={form.weight}
              onChange={setField("weight")}
            />
          </div>
          <div className="field">
            <label className="field-label">Целевой вес, кг</label>
            <input
              className="input"
              type="number"
              step="0.1"
              min="30"
              max="300"
              value={form.targetWeight}
              onChange={setField("targetWeight")}
            />
          </div>
        </div>
        <div style={{ height: 14 }} />
        <div className="field">
          <label className="field-label">Главная цель</label>
          <textarea
            className="textarea"
            rows={2}
            maxLength={300}
            value={form.goal}
            onChange={setField("goal")}
          />
        </div>
        <div style={{ height: 14 }} />
        <div className="field">
          <label className="field-label">Примечание к цели (срок, темп)</label>
          <input
            className="input"
            type="text"
            maxLength={200}
            value={form.goalNote}
            onChange={setField("goalNote")}
          />
        </div>

        {nutritionReady && (
          <>
            <div style={{ height: 14 }} />
            <div className="label">
              Ориентир КБЖУ (согласован с нутрициологом)
            </div>
            <div className="form-row-4">
              <div className="field">
                <label className="field-label">Калории, ккал / день</label>
                <input
                  className="input"
                  type="number"
                  min="800"
                  max="6000"
                  value={form.calories}
                  onChange={setField("calories")}
                />
              </div>
              <div className="field">
                <label className="field-label">Белки, %</label>
                <input
                  className="input"
                  type="number"
                  min="5"
                  max="90"
                  value={form.proteinPct}
                  onChange={setField("proteinPct")}
                />
              </div>
              <div className="field">
                <label className="field-label">Жиры, %</label>
                <input
                  className="input"
                  type="number"
                  min="5"
                  max="90"
                  value={form.fatPct}
                  onChange={setField("fatPct")}
                />
              </div>
              <div className="field">
                <label className="field-label">Углеводы, %</label>
                <input
                  className="input"
                  type="number"
                  min="5"
                  max="90"
                  value={form.carbsPct}
                  onChange={setField("carbsPct")}
                />
              </div>
            </div>
            <p className="state-note" style={{ marginTop: 6 }}>
              Сумма процентов белков, жиров и углеводов должна равняться 100.
            </p>
          </>
        )}

        {planReady && (
          <>
            <div style={{ height: 14 }} />
            <div className="label">План недели (согласован с тренером)</div>
            <div>
              {plan.map((row, index) => (
                <div className="plan-editor-row" key={index}>
                  <select
                    className="select"
                    aria-label="День недели"
                    value={String(row.day)}
                    onChange={(event) =>
                      setPlanRow(index, "day", event.target.value)
                    }
                  >
                    {WEEK_DAYS.map((label, dayIndex) => (
                      <option value={String(dayIndex + 1)} key={label}>
                        {label}
                      </option>
                    ))}
                  </select>
                  <input
                    className="input"
                    type="text"
                    maxLength={80}
                    value={row.title}
                    placeholder="Upper Body A"
                    onChange={(event) =>
                      setPlanRow(index, "title", event.target.value)
                    }
                  />
                  <input
                    className="input"
                    type="text"
                    maxLength={160}
                    value={row.description}
                    placeholder="Упражнения и примечания"
                    onChange={(event) =>
                      setPlanRow(index, "description", event.target.value)
                    }
                  />
                  <select
                    className="select"
                    aria-label="Статус"
                    value={row.status}
                    onChange={(event) =>
                      setPlanRow(index, "status", event.target.value)
                    }
                  >
                    {Object.entries(PLAN_STATUSES).map(([value, meta]) => (
                      <option value={value} key={value}>
                        {meta.label}
                      </option>
                    ))}
                  </select>
                  <button
                    className="btn-icon danger"
                    type="button"
                    title="Убрать день"
                    aria-label="Убрать день из плана"
                    onClick={() =>
                      setPlan((rows) => rows.filter((_, i) => i !== index))
                    }
                  >
                    <Icon paths={ICONS.cross} />
                  </button>
                </div>
              ))}
            </div>
            <div style={{ marginTop: 10 }}>
              <button
                className="btn btn-outline btn-sm"
                type="button"
                onClick={() =>
                  setPlan((rows) => [
                    ...rows,
                    { day: 1, title: "", description: "", status: "planned" },
                  ])
                }
              >
                + Добавить день
              </button>
            </div>
          </>
        )}

        {!nutritionReady && !planReady && (
          <p className="state-note" style={{ marginTop: 14 }}>
            КБЖУ и план тренировок появятся здесь после согласования с
            AI-нутрициологом и AI-тренером.
          </p>
        )}

        {error && <div className="field-error">{error}</div>}
        <div className="form-actions">
          <button className="btn btn-outline" type="button" onClick={onCancel}>
            Отмена
          </button>
          <button className="btn btn-primary" type="submit">
            Сохранить
          </button>
        </div>
      </form>
    </div>
  );
}
