/** Каркас интерфейса: боковое меню, баннер backend, маршруты экранов. */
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
  const { isAuthenticated } = useAuth();
  const location = useLocation();

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }
  return children;
}

export default function App() {
  const { backend, checkBackend } = useApp();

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
        <main className="main">
          <Routes>
            <Route path="/" element={<Navigate to="/home" replace />} />
            <Route path="/home" element={<Home />} />
            <Route path="/login" element={<Login />} />
            <Route
              path="/trainer"
              element={
                <RequireAuth>
                  <Chat persona={PERSONAS.trainer} />
                </RequireAuth>
              }
            />
            <Route
              path="/nutri"
              element={
                <RequireAuth>
                  <Chat persona={PERSONAS.nutri} />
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
