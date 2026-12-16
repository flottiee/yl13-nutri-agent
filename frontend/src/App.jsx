/** Каркас интерфейса: боковое меню, баннер backend, маршруты экранов. */
import { useEffect, useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";

import { useApp } from "./AppContext.jsx";
import { useAuth } from "./auth/AuthContext.jsx";
import Sidebar from "./components/Sidebar.jsx";
import Chat from "./screens/Chat.jsx";
import Home from "./screens/Home.jsx";
import Login from "./screens/Login.jsx";
import Profile from "./screens/Profile.jsx";
import Progress from "./screens/Progress.jsx";
import { PERSONAS } from "./chat/personas.js";

/**
 * Пока пользователь не авторизован, ему доступна только главная страница.
 * Остальные разделы перенаправляют на вход и возвращают назад после входа.
 */
function RequireAuth({ children }) {
  const { isAuthenticated, loading, error } = useAuth();
  const { accountReady, accountError, retryAccount } = useApp();
  const location = useLocation();

  if (loading) return <p role="status">Проверяем сессию…</p>;
  if (error) return null;
  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }
  if (accountError)
    return (
      <div className="backend-banner" role="alert">
        <span>{accountError.message}</span>
        <button
          className="btn btn-outline btn-sm"
          type="button"
          onClick={retryAccount}
        >
          Загрузить данные снова
        </button>
      </div>
    );
  if (!accountReady) return <p role="status">Загружаем данные аккаунта…</p>;
  return children;
}

const returnPaths = new Set([
  "/trainer",
  "/nutri",
  "/combined",
  "/progress",
  "/profile",
]);

function Entry() {
  const { isAuthenticated, loading } = useAuth();
  const [target] = useState(() => sessionStorage.getItem("nutri.login-return"));
  useEffect(() => {
    if (!loading) sessionStorage.removeItem("nutri.login-return");
  }, [loading]);
  if (loading) return <p role="status">Проверяем сессию…</p>;
  return (
    <Navigate
      to={isAuthenticated && returnPaths.has(target) ? target : "/home"}
      replace
    />
  );
}

export default function App() {
  const { backend, checkBackend } = useApp();
  const { error, refresh } = useAuth();

  return (
    <>
      <Sidebar />
      <div className="content">
        {backend.error && (
          <div className="backend-banner">
            <span>{backend.error.message}</span>
            <button
              className="btn btn-outline btn-sm"
              type="button"
              onClick={checkBackend}
            >
              Проверить снова
            </button>
          </div>
        )}
        {error && (
          <div className="backend-banner" role="alert">
            <span>{error.message}</span>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={refresh}
            >
              Проверить сессию
            </button>
          </div>
        )}
        <main className="main">
          <Routes>
            <Route path="/" element={<Entry />} />
            <Route path="/home" element={<Home />} />
            <Route path="/login" element={<Login />} />
            <Route
              path="/trainer"
              element={
                <RequireAuth>
                  <Chat key="trainer" persona={PERSONAS.trainer} />
                </RequireAuth>
              }
            />
            <Route
              path="/nutri"
              element={
                <RequireAuth>
                  <Chat key="nutri" persona={PERSONAS.nutri} />
                </RequireAuth>
              }
            />
            <Route
              path="/combined"
              element={
                <RequireAuth>
                  <Chat key="combined" persona={PERSONAS.combined} />
                </RequireAuth>
              }
            />
            <Route
              path="/progress"
              element={
                <RequireAuth>
                  <Progress />
                </RequireAuth>
              }
            />
            <Route
              path="/profile"
              element={
                <RequireAuth>
                  <Profile />
                </RequireAuth>
              }
            />
            <Route path="*" element={<Navigate to="/home" replace />} />
          </Routes>
        </main>
      </div>
    </>
  );
}
