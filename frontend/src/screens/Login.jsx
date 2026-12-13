import { Navigate, useLocation } from "react-router-dom";

import { useAuth } from "../auth/AuthContext.jsx";
import { usePageTitle } from "../lib/usePageTitle.js";

export default function Login() {
  usePageTitle("Вход");
  const { isAuthenticated, loading, login } = useAuth();
  const location = useLocation();

  if (loading) return <p role="status">Проверяем сессию…</p>;
  if (isAuthenticated) return <Navigate to="/home" replace />;

  function startLogin() {
    if (location.state?.from) {
      sessionStorage.setItem("nutri.login-return", location.state.from);
    } else {
      sessionStorage.removeItem("nutri.login-return");
    }
    login();
  }

  return (
    <div className="screen auth-screen">
      <section className="card auth-card">
        <header className="auth-head">
          <h1 className="auth-title">AURA Fit</h1>
          <p className="auth-subtitle">Войдите, чтобы открыть свои чаты, прогресс и профиль</p>
        </header>
        {new URLSearchParams(location.search).has("login_error") && (
          <p role="alert" className="field-error">Вход через Яндекс отменён.</p>
        )}
        <button className="btn btn-primary auth-submit" type="button" onClick={startLogin}>
          Войти через Яндекс ID
        </button>
      </section>
    </div>
  );
}
