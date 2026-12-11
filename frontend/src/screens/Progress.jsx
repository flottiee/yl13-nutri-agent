/**
 * Экран «Прогресс»: график динамики и журнал записей.
 * Backend не хранит прогресс — данные в localStorage браузера.
 */
import { useRef, useState } from "react";

import { formatDateInput, todayIso } from "../lib/format.js";
import { usePageTitle } from "../lib/usePageTitle.js";
import { useToast } from "../ui/Toast.jsx";
import Modal from "../ui/Modal.jsx";
import { Icon, ICONS } from "../ui/Icons.jsx";
import {
  getEntries, addEntry, removeEntry, removeDemoEntries, uniqueNames,
} from "../store/journal.js";

const KINDS = {
  strength: { label: "Силовые (кг)", unit: "кг", color: "var(--trainer)", secondaryLabel: "Подходы × повторы, напр. 4 × 8" },
  cardio: { label: "Бег (км)", unit: "км", color: "var(--nutri)", secondaryLabel: "Время и пульс, напр. 32 мин (пульс 148)" },
};

const PLOT = { left: 40, right: 750, top: 40, bottom: 185, datesY: 215 };

function scale(series) {
  let min = Math.min(...series.map((point) => point.value));
  let max = Math.max(...series.map((point) => point.value));
  if (min === max) { min -= 1; max += 1; }
  const span = max - min;
  min -= span * 0.12;
  max += span * 0.12;
  return { min, max };
}

export default function Progress() {
  usePageTitle("Прогресс");
  const { toastSuccess } = useToast();

  const [entries, setEntries] = useState(() => getEntries());
  const [kind, setKind] = useState("strength");
  const [exercise, setExercise] = useState(null);
  const [modal, setModal] = useState(null); // { type: "add" } | { type: "remove", entry }

  const refreshEntries = () => setEntries(getEntries());

  const names = uniqueNames(entries, kind);
  const currentExercise = names.includes(exercise) ? exercise : (names[0] ?? null);

  const series = entries
    .filter((entry) => entry.kind === kind && entry.name === currentExercise)
    .map((entry) => ({ date: entry.date, value: entry.value }))
    .sort((a, b) => a.date.localeCompare(b.date));

  const chartTitle = currentExercise
    ? `${currentExercise} (${KINDS[kind].unit})`
    : (kind === "strength" ? "Силовые результаты" : "Дистанция пробежек");

  const hasDemoEntries = entries.some((entry) => entry.is_demo);

  function confirmRemove(entry) {
    removeEntry(entry.id);
    setModal(null);
    refreshEntries();
  }

  // ── График (SVG) ───────────────────────────────────────────

  const gridLines = [0.25, 0.5, 0.75].map((fraction) => {
    const y = PLOT.top + (PLOT.bottom - PLOT.top) * fraction;
    return (
      <line key={fraction} x1="0" y1={y} x2="800" y2={y} stroke="var(--grid-line)" strokeDasharray="4 4" />
    );
  });

  let chartBody = null;

  if (series.length === 0) {
    chartBody = (
      <text x="400" y="120" textAnchor="middle" fill="var(--text-light)" fontSize="14">
        Записей этого типа пока нет
      </text>
    );
  } else {
    const { min, max } = scale(series);
    const x = (index) =>
      series.length === 1
        ? (PLOT.left + PLOT.right) / 2
        : PLOT.left + ((PLOT.right - PLOT.left) * index) / (series.length - 1);
    const y = (value) => PLOT.bottom - ((value - min) / (max - min)) * (PLOT.bottom - PLOT.top);

    const linePoints = series.map((point, index) => `${x(index).toFixed(1)},${y(point.value).toFixed(1)}`);
    const linePath = `M ${linePoints.join(" L ")}`;
    const areaPath = `${linePath} L ${x(series.length - 1).toFixed(1)},${PLOT.bottom} L ${x(0).toFixed(1)},${PLOT.bottom} Z`;
    const kindColor = KINDS[kind].color;

    chartBody = (
      <>
        <path d={areaPath} fill={kindColor} opacity="0.12" />
        <path d={linePath} fill="none" stroke={kindColor} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        {series.map((point, index) => {
          const isLast = index === series.length - 1;
          const cx = x(index).toFixed(1);
          const cy = y(point.value).toFixed(1);
          return (
            <g key={index}>
              <circle
                cx={cx}
                cy={cy}
                r={isLast ? 6 : 5}
                fill={isLast ? kindColor : "var(--surface)"}
                stroke={kindColor}
                strokeWidth="2.5"
              />
              <text
                x={cx}
                y={cy - 14}
                textAnchor="middle"
                fontSize="12"
                fontWeight="600"
                fill={isLast ? kindColor : "var(--text)"}
              >
                {point.value} {KINDS[kind].unit}
              </text>
              <text
                x={cx}
                y={PLOT.datesY}
                textAnchor="middle"
                fontSize="12"
                fill={isLast ? "var(--text)" : "var(--text-light)"}
                fontWeight={isLast ? "500" : undefined}
              >
                {formatDateInput(point.date)}
              </text>
            </g>
          );
        })}
      </>
    );
  }

  // ── Журнал ────────────────────────────────────────────────

  const sortedEntries = [...entries].sort((a, b) => b.date.localeCompare(a.date));

  return (
    <div className="screen">
      <div className="page-header">
        <div>
          <h1 className="page-title">Прогресс тренировок</h1>
          <p className="page-subtitle">Отслеживайте рабочие веса, повторения и кардио-дистанции</p>
        </div>
        <button className="btn btn-primary" type="button" onClick={() => setModal({ type: "add" })}>
          + Добавить запись
        </button>
      </div>

      <div className="card" style={{ marginBottom: 24 }}>
        <div className="chart-head">
          <div>
            <div className="label">Динамика результата</div>
            <div className="chart-title">{chartTitle}</div>
          </div>
          <div className="chart-controls">
            <div className="tabs">
              <button
                className={`tab${kind === "strength" ? " active" : ""}`}
                type="button"
                onClick={() => setKind("strength")}
              >
                {KINDS.strength.label}
              </button>
              <button
                className={`tab${kind === "cardio" ? " active" : ""}`}
                type="button"
                onClick={() => setKind("cardio")}
              >
                {KINDS.cardio.label}
              </button>
            </div>
            {names.length > 0 && (
              <select
                className="select"
                style={{ maxWidth: 260 }}
                aria-label="Упражнение"
                value={currentExercise ?? ""}
                onChange={(event) => setExercise(event.target.value)}
              >
                {names.map((name) => (
                  <option value={name} key={name}>{name}</option>
                ))}
              </select>
            )}
          </div>
        </div>
        <div className="chart-wrap">
          <svg className="chart-svg" viewBox="0 0 800 230" role="img" aria-label={`График прогресса: ${currentExercise ?? ""}`}>
            {gridLines}
            {chartBody}
          </svg>
        </div>
      </div>

      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
          <h3 style={{ fontSize: 16, fontWeight: 600 }}>Журнал подходов и дистанций</h3>
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            {hasDemoEntries ? (
              <>
                <span className="demo-tag">есть демо-записи</span>
                <button
                  className="btn btn-outline btn-sm"
                  type="button"
                  onClick={() => {
                    removeDemoEntries();
                    refreshEntries();
                    toastSuccess("Демо-записи удалены");
                  }}
                >
                  Удалить демо-записи
                </button>
              </>
            ) : (
              <span className="state-note">Данные хранятся локально в браузере</span>
            )}
          </div>
        </div>
        <div className="table-scroll">
          <table className="table-wrap">
            <thead>
              <tr>
                <th>Упражнение / Активность</th>
                <th>Вес / Дистанция</th>
                <th>Подходы / Время</th>
                <th>Комментарий</th>
                <th>Дата</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {!sortedEntries.length ? (
                <tr>
                  <td colSpan="6">
                    <div className="empty-state">
                      Записей пока нет. Добавьте первую запись кнопкой «+ Добавить запись».
                    </div>
                  </td>
                </tr>
              ) : (
                sortedEntries.map((entry) => (
                  <tr key={entry.id}>
                    <td style={{ fontWeight: 500 }}>
                      {entry.name}{" "}
                      <span className="tag-type">{entry.kind === "strength" ? "Силовая" : "Кардио"}</span>
                      {entry.is_demo && <span className="demo-tag" style={{ marginLeft: 6 }}>демо</span>}
                    </td>
                    <td className="tabular" style={{ fontWeight: 600 }}>
                      {entry.value} {KINDS[entry.kind].unit}
                    </td>
                    <td className="tabular">{entry.secondary}</td>
                    <td style={{ color: "var(--text-muted)" }}>{entry.comment || "—"}</td>
                    <td style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                      {formatDateInput(entry.date)}
                    </td>
                    <td>
                      <button
                        className="btn-icon danger"
                        type="button"
                        title="Удалить запись"
                        aria-label={`Удалить запись ${entry.name}`}
                        onClick={() => setModal({ type: "remove", entry })}
                      >
                        <Icon paths={ICONS.trash} />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {modal?.type === "remove" && (
        <Modal title="Удаление записи" onClose={() => setModal(null)}>
          <div>
            <p style={{ fontSize: 14, color: "var(--text-muted)", lineHeight: 1.5 }}>
              Удалить запись «{modal.entry.name}, {modal.entry.value} {KINDS[modal.entry.kind].unit}»?
            </p>
            <div className="form-actions">
              <button className="btn btn-outline" type="button" onClick={() => setModal(null)}>
                Отмена
              </button>
              <button className="btn btn-danger" type="button" onClick={() => confirmRemove(modal.entry)}>
                Удалить
              </button>
            </div>
          </div>
        </Modal>
      )}

      {modal?.type === "add" && (
        <AddEntryModal
          defaultKind={kind}
          onClose={() => setModal(null)}
          onSaved={(record) => {
            setModal(null);
            setKind(record.kind);
            setExercise(record.name);
            refreshEntries();
            toastSuccess("Запись добавлена");
          }}
        />
      )}
    </div>
  );
}

// ── Форма добавления записи ─────────────────────────────────

function AddEntryModal({ defaultKind, onClose, onSaved }) {
  const [kind, setKind] = useState(defaultKind);
  const [error, setError] = useState(null);
  const nameListId = useRef(`exercise-names-${Math.random().toString(36).slice(2, 8)}`);

  const meta = KINDS[kind];
  const names = uniqueNames(getEntries(), kind);

  return (
    <Modal title="Новая запись о тренировке" onClose={onClose}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const name = String(data.get("name") ?? "").trim();
          const value = Number(data.get("value"));

          if (!name) {
            setError("Укажите название упражнения или активности.");
            return;
          }
          if (!Number.isFinite(value) || value <= 0) {
            setError("Укажите вес или дистанцию больше нуля.");
            return;
          }

          const record = addEntry({
            name,
            kind,
            value,
            secondary: String(data.get("secondary") ?? "").trim(),
            comment: String(data.get("comment") ?? "").trim(),
            date: String(data.get("date") ?? "") || todayIso(),
          });
          onSaved(record);
        }}
      >
        <div className="form-row">
          <div className="field">
            <label className="field-label">Тип записи</label>
            <select
              className="select"
              value={kind}
              onChange={(event) => setKind(event.target.value)}
            >
              <option value="strength">Силовая тренировка</option>
              <option value="cardio">Кардио (бег)</option>
            </select>
          </div>
          <div className="field">
            <label className="field-label">Упражнение / активность</label>
            <input
              className="input"
              type="text"
              name="name"
              maxLength={80}
              placeholder="Например, Жим гантелей 30°"
              list={nameListId.current}
            />
            <datalist id={nameListId.current}>
              {names.map((name) => (
                <option value={name} key={name} />
              ))}
            </datalist>
          </div>
        </div>
        <div className="form-row" style={{ marginTop: 14 }}>
          <div className="field">
            <label className="field-label">{meta.unit === "кг" ? "Вес, кг" : "Дистанция, км"}</label>
            <input
              className="input"
              type="number"
              name="value"
              step="0.1"
              min="0"
              placeholder={meta.unit === "кг" ? "32" : "6.4"}
            />
          </div>
          <div className="field">
            <label className="field-label">{meta.secondaryLabel}</label>
            <input
              className="input"
              type="text"
              name="secondary"
              maxLength={60}
              placeholder={meta.secondaryLabel}
            />
          </div>
        </div>
        <div className="form-row" style={{ marginTop: 14 }}>
          <div className="field">
            <label className="field-label">Комментарий</label>
            <input className="input" type="text" name="comment" maxLength={200} placeholder="Самочувствие, техника, темп…" />
          </div>
          <div className="field">
            <label className="field-label">Дата</label>
            <input className="input" type="date" name="date" defaultValue={todayIso()} max={todayIso()} />
          </div>
        </div>
        {error && <div className="field-error">{error}</div>}
        <div className="form-actions">
          <button className="btn btn-outline" type="button" onClick={onClose}>
            Отмена
          </button>
          <button className="btn btn-primary" type="submit">
            Сохранить
          </button>
        </div>
      </form>
    </Modal>
  );
}
