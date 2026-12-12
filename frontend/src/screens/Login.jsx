/**
 * Экран входа и регистрации. При регистрации сразу запрашиваем параметры,
 * которые нужны агентам (пол, рост, текущий и целевой вес). После входа
 * открываются чаты, прогресс и профиль. Если пользователь уже авторизован —
 * сразу перенаправляем в нужный раздел.
 */
import { useState } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { useAuth } from "../auth/AuthContext.jsx";
import { usePageTitle } from "../lib/usePageTitle.js";
import { GENDERS } from "../store/profile.js";
import { useToast } from "../ui/Toast.jsx";

const EMPTY_FORM = {
  name: "",
  gender: "male",
  height: "",
  weight: "",
  targetWeight: "",
  email: "",
  password: "",
  confirm: "",
};

function toNumber(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export default function Login() {
  usePageTitle("Вход");
  const { isAuthenticated, login, register } = useAuth();
  const { toastSuccess, toastError } = useToast();
  const location = useLocation();
  const from = location.state?.from || "/home";

  const [mode, setMode] = useState("login");
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  if (isAuthenticated) return <Navigate to={from} replace />;

  const setField = (name) => (event) =>
    setForm((current) => ({ ...current, [name]: event.target.value }));

  function switchMode(next) {
    setMode(next);
    setError(null);
  }

  function validateRegister() {
    if (!form.name.trim()) return "Укажите имя.";
    const height = toNumber(form.height);
    if (height === null || height < 100 || height > 250)
      return "Укажите рост в диапазоне 100–250 см.";
    const weight = toNumber(form.weight);
    if (weight === null || weight < 30 || weight > 300)
      return "Укажите текущий вес в диапазоне 30–300 кг.";
    const targetWeight = toNumber(form.targetWeight);
    if (targetWeight === null || targetWeight < 30 || targetWeight > 300) {
      return "Укажите целевой вес в диапазоне 30–300 кг.";
    }
    if (form.password.length < 6)
      return "Пароль должен быть не короче 6 символов.";
    if (form.password !== form.confirm) return "Пароли не совпадают.";
    return null;
  }

  async function submit(event) {
    event.preventDefault();
    setError(null);
    const email = form.email.trim();
    const password = form.password;

    if (!email || !password) {
      setError("Укажите email и пароль.");
      return;
    }

    let payload;
    if (mode === "register") {
      const message = validateRegister();
      if (message) {
        setError(message);
        return;
      }
      payload = {
        name: form.name.trim(),
        email,
        password,
        gender: form.gender,
        height: toNumber(form.height),
        weight: toNumber(form.weight),
        targetWeight: toNumber(form.targetWeight),
      };
    }

    setBusy(true);
    try {
      if (mode === "register") {
        await register(payload);
        toastSuccess("Аккаунт создан");
      } else {
        await login({ email, password });
        toastSuccess("Вы вошли в аккаунт");
      }
      // Дальше сработает <Navigate> выше после смены состояния авторизации.
    } catch (err) {
      setError(err.message);
      toastError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="screen auth-screen">
      <div className="card auth-card">
        <div className="auth-head">
          <h1 className="auth-title">AURA Fit</h1>
          <p className="auth-subtitle">
            {mode === "login"
              ? "Войдите, чтобы открыть свои чаты, прогресс и профиль"
              : "Создайте аккаунт — данные нужны, чтобы агенты подобрали план"}
          </p>
        </div>

        <div className="tabs auth-tabs">
          <button
            className={`tab${mode === "login" ? " active" : ""}`}
            type="button"
            onClick={() => switchMode("login")}
          >
            Вход
          </button>
          <button
            className={`tab${mode === "register" ? " active" : ""}`}
            type="button"
            onClick={() => switchMode("register")}
          >
            Регистрация
          </button>
        </div>

        <form className="auth-form" onSubmit={submit}>
          {mode === "register" && (
            <>
              <div className="field">
                <label className="field-label" htmlFor="auth-name">
                  Имя
                </label>
                <input
                  className="input"
                  id="auth-name"
                  type="text"
                  maxLength={80}
                  autoComplete="name"
                  value={form.name}
                  onChange={setField("name")}
                  placeholder="Как к вам обращаться"
                />
              </div>

              <div className="form-row">
                <div className="field">
                  <label className="field-label" htmlFor="auth-gender">
                    Пол
                  </label>
                  <select
                    className="select"
                    id="auth-gender"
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
                <div className="field">
                  <label className="field-label" htmlFor="auth-height">
                    Рост, см
                  </label>
                  <input
                    className="input"
                    id="auth-height"
                    type="number"
                    min="100"
                    max="250"
                    value={form.height}
                    onChange={setField("height")}
                    placeholder="181"
                  />
                </div>
              </div>

              <div className="form-row">
                <div className="field">
                  <label className="field-label" htmlFor="auth-weight">
                    Текущий вес, кг
                  </label>
                  <input
                    className="input"
                    id="auth-weight"
                    type="number"
                    step="0.1"
                    min="30"
                    max="300"
                    value={form.weight}
                    onChange={setField("weight")}
                    placeholder="78.4"
                  />
                </div>
                <div className="field">
                  <label className="field-label" htmlFor="auth-target">
                    Целевой вес, кг
                  </label>
                  <input
                    className="input"
                    id="auth-target"
                    type="number"
                    step="0.1"
                    min="30"
                    max="300"
                    value={form.targetWeight}
                    onChange={setField("targetWeight")}
                    placeholder="74.0"
                  />
                </div>
              </div>
            </>
          )}

          <div className="field">
            <label className="field-label" htmlFor="auth-email">
              Email
            </label>
            <input
              className="input"
              id="auth-email"
              type="email"
              autoComplete="email"
              value={form.email}
              onChange={setField("email")}
              placeholder="you@example.com"
            />
          </div>

          <div className="field">
            <label className="field-label" htmlFor="auth-password">
              Пароль
            </label>
            <input
              className="input"
              id="auth-password"
              type="password"
              autoComplete={
                mode === "login" ? "current-password" : "new-password"
              }
              value={form.password}
              onChange={setField("password")}
              placeholder="••••••"
            />
          </div>

          {mode === "register" && (
            <div className="field">
              <label className="field-label" htmlFor="auth-confirm">
                Повторите пароль
              </label>
              <input
                className="input"
                id="auth-confirm"
                type="password"
                autoComplete="new-password"
                value={form.confirm}
                onChange={setField("confirm")}
              />
            </div>
          )}

          {error && <div className="field-error">{error}</div>}

          <button
            className="btn btn-primary auth-submit"
            type="submit"
            disabled={busy}
          >
            {busy
              ? "Подождите…"
              : mode === "login"
                ? "Войти"
                : "Создать аккаунт"}
          </button>
        </form>

        <p className="auth-note" style={{ marginTop: 14 }}>
          Пока backend-авторизация не подключена, аккаунт хранится только в этом
          браузере. КБЖУ и план тренировок появятся после согласования с
          AI-агентами.
        </p>
      </div>
    </div>
  );
}
