/** Левое меню: навигация, переключатель темы, карточка пользователя. */
import { NavLink, Link } from "react-router-dom";

import { useApp } from "../AppContext.jsx";
import { initials, formatWeight } from "../lib/format.js";
import { Icon, ICONS } from "../ui/Icons.jsx";

const NAV_ITEMS = [
  { to: "/home", icon: ICONS.home, label: "Главная", title: "Главная" },
  { to: "/trainer", icon: ICONS.trainer, label: "AI-Тренер", title: "AI-Тренер" },
  { to: "/nutri", icon: ICONS.nutri, label: "AI-Нутрициолог", title: "AI-Нутрициолог" },
  { to: "/progress", icon: ICONS.chart, label: "Прогресс", title: "Прогресс" },
  { to: "/profile", icon: ICONS.user, label: "Профиль", title: "Профиль" },
];

export default function Sidebar() {
  const { theme, toggleTheme, profile } = useApp();

  return (
    <aside className="sidebar">
      <div>
        <Link className="brand" to="/home">
          <div className="brand-mark">A</div>
          <span>AURA Fit</span>
        </Link>

        <div className="nav-section-label">Навигация</div>
        <nav className="nav-list">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              title={item.title}
              className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}
            >
              <Icon paths={item.icon} size={20} />
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>
      </div>

      <div className="sidebar-bottom">
        <button className="theme-toggle" type="button" title="Переключить тему" onClick={toggleTheme}>
          <span className="theme-toggle-left">
            <Icon paths={theme === "dark" ? ICONS.sun : ICONS.moon} />
            <span className="theme-label">
              {theme === "dark" ? "Светлая тема" : "Тёмная тема"}
            </span>
          </span>
          <span className="switch-pill" aria-hidden="true"></span>
        </button>

        <Link className="sidebar-footer" to="/profile">
          <div className="avatar">{initials(profile.name)}</div>
          <div className="sidebar-user-info">
            <div className="sidebar-user-name">{profile.name || "Профиль не задан"}</div>
            <div className="sidebar-user-goal">
              {profile.targetWeight ? `Цель: ${formatWeight(profile.targetWeight)}` : ""}
            </div>
          </div>
        </Link>
      </div>
    </aside>
  );
}
