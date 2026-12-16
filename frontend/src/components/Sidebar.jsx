/** Левое меню: навигация, переключатель темы, карточка пользователя. */
import { NavLink, Link, useNavigate } from "react-router-dom";

import { useApp } from "../AppContext.jsx";
import { useAuth } from "../auth/AuthContext.jsx";
import { initials, formatWeight } from "../lib/format.js";
import { useState } from "react";
import { useToast } from "../ui/Toast.jsx";
import { Icon, ICONS } from "../ui/Icons.jsx";

// Разделы с public: true доступны без входа — сейчас это только «Главная».
const NAV_ITEMS = [
  {
    to: "/home",
    icon: ICONS.home,
    label: "Главная",
    title: "Главная",
    public: true,
  },
  {
    to: "/combined",
    icon: ICONS.sparkle,
    label: "AURA Chat",
    title: "Командный чат — тренер и нутрициолог вместе",
    badge: "2 в 1",
    highlight: true,
  },
  {
    group: "agents",
    icon: ICONS.folder,
    label: "AI-агенты",
    items: [
      {
        to: "/trainer",
        icon: ICONS.trainer,
        label: "AI-Тренер",
        title: "AI-Тренер",
      },
      {
        to: "/nutri",
        icon: ICONS.nutri,
        label: "AI-Нутрициолог",
        title: "AI-Нутрициолог",
      },
    ],
  },
  { to: "/progress", icon: ICONS.chart, label: "Прогресс", title: "Прогресс" },
  { to: "/profile", icon: ICONS.user, label: "Профиль", title: "Профиль" },
];

export default function Sidebar() {
  const { theme, toggleTheme, sidebarCollapsed, toggleSidebar, profile } =
    useApp();
  const { isAuthenticated, logout } = useAuth();
  const navigate = useNavigate();
  const { toastError } = useToast();
  const [leaving, setLeaving] = useState(false);
  const [agentsOpen, setAgentsOpen] = useState(true);

  const items = NAV_ITEMS.map((item) =>
    item.group
      ? {
          ...item,
          items: item.items.filter((sub) => sub.public || isAuthenticated),
        }
      : item,
  ).filter((item) =>
    item.group ? item.items.length > 0 : item.public || isAuthenticated,
  );
  const showAgents = sidebarCollapsed || agentsOpen;

  async function handleLogout() {
    setLeaving(true);
    try {
      await logout();
      navigate("/home");
    } catch (error) {
      toastError(error);
    } finally {
      setLeaving(false);
    }
  }

  return (
    <aside className={`sidebar${sidebarCollapsed ? " sidebar-collapsed" : ""}`}>
      <div>
        <div className="sidebar-head">
          <Link className="brand" to="/home">
            <div className="brand-mark">A</div>
            <span className="sidebar-label">AURA Fit</span>
          </Link>
          <button
            className="btn-icon sidebar-collapse"
            type="button"
            title={sidebarCollapsed ? "Развернуть меню" : "Свернуть меню"}
            aria-label={sidebarCollapsed ? "Развернуть меню" : "Свернуть меню"}
            aria-expanded={!sidebarCollapsed}
            onClick={toggleSidebar}
          >
            <Icon paths={ICONS.panel} size={18} />
          </button>
        </div>

        <div className="nav-section-label">Навигация</div>
        <nav className="nav-list">
          {items.map((item) =>
            item.group ? (
              <div className="nav-group" key={item.group}>
                {!sidebarCollapsed && (
                  <button
                    className="nav-item nav-group-toggle"
                    type="button"
                    title={item.label}
                    aria-expanded={agentsOpen}
                    onClick={() => setAgentsOpen((open) => !open)}
                  >
                    <Icon paths={item.icon} size={20} />
                    <span className="sidebar-label">{item.label}</span>
                    <span
                      className="nav-caret sidebar-label"
                      aria-hidden="true"
                    >
                      <Icon paths={ICONS.chevron} size={16} />
                    </span>
                  </button>
                )}
                {showAgents && (
                  <div className="nav-sub">
                    {item.items.map((sub) => (
                      <NavLink
                        key={sub.to}
                        to={sub.to}
                        title={sub.title}
                        className={({ isActive }) =>
                          `nav-item nav-subitem${isActive ? " active" : ""}`
                        }
                      >
                        <Icon paths={sub.icon} size={20} />
                        <span className="sidebar-label">{sub.label}</span>
                      </NavLink>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <NavLink
                key={item.to}
                to={item.to}
                title={item.title}
                className={({ isActive }) =>
                  `nav-item${isActive ? " active" : ""}${
                    item.highlight ? " nav-item-highlight" : ""
                  }`
                }
              >
                <Icon paths={item.icon} size={20} />
                <span className="sidebar-label">{item.label}</span>
                {item.badge && (
                  <span className="nav-badge sidebar-label">{item.badge}</span>
                )}
              </NavLink>
            ),
          )}
        </nav>
      </div>

      <div className="sidebar-bottom">
        <button
          className="theme-toggle"
          type="button"
          title="Переключить тему"
          onClick={toggleTheme}
        >
          <span className="theme-toggle-left">
            <Icon paths={theme === "dark" ? ICONS.moon : ICONS.sun} />
            <span className="theme-label">
              {theme === "dark" ? "Тёмная тема" : "Светлая тема"}
            </span>
          </span>
          <span className="switch-pill" aria-hidden="true"></span>
        </button>

        {isAuthenticated ? (
          <>
            <Link className="sidebar-footer" to="/profile" title="Профиль">
              <div className="avatar">
                {initials(profile.name || "Аккаунт")}
              </div>
              <div className="sidebar-user-info">
                <div className="sidebar-user-name">
                  {profile.name || "Аккаунт"}
                </div>
                <div className="sidebar-user-goal">
                  {profile.targetWeight
                    ? `Цель: ${formatWeight(profile.targetWeight)}`
                    : ""}
                </div>
              </div>
            </Link>
            <button
              className="btn btn-outline btn-sm sidebar-logout"
              type="button"
              title="Выйти"
              onClick={handleLogout}
              disabled={leaving}
            >
              <Icon paths={ICONS.logout} size={16} />
              <span className="sidebar-label">Выйти</span>
            </button>
          </>
        ) : (
          <Link
            className="btn btn-primary sidebar-login"
            to="/login"
            title="Войти"
          >
            <Icon paths={ICONS.login} size={16} />
            <span className="sidebar-label">Войти</span>
          </Link>
        )}
      </div>
    </aside>
  );
}
