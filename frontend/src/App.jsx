/** Каркас интерфейса: боковое меню, баннер backend, маршруты экранов. */
import { Navigate, Route, Routes } from "react-router-dom";

import { useApp } from "./AppContext.jsx";
import Sidebar from "./components/Sidebar.jsx";
import Chat from "./screens/Chat.jsx";
import Home from "./screens/Home.jsx";
import Profile from "./screens/Profile.jsx";
import Progress from "./screens/Progress.jsx";
import { PERSONAS } from "./chat/personas.js";

export default function App() {
  const { backend, checkBackend } = useApp();

  return (
    <>
      <Sidebar />
      <div className="content">
        {backend.error && (
          <div className="backend-banner">
            <span>{backend.error.message}</span>
            <button className="btn btn-outline btn-sm" type="button" onClick={checkBackend}>
              Проверить снова
            </button>
          </div>
        )}
        <main className="main">
          <Routes>
            <Route path="/" element={<Navigate to="/home" replace />} />
            <Route path="/home" element={<Home />} />
            <Route path="/trainer" element={<Chat persona={PERSONAS.trainer} />} />
            <Route path="/nutri" element={<Chat persona={PERSONAS.nutri} />} />
            <Route path="/progress" element={<Progress />} />
            <Route path="/profile" element={<Profile />} />
            <Route path="*" element={<Navigate to="/home" replace />} />
          </Routes>
        </main>
      </div>
    </>
  );
}
