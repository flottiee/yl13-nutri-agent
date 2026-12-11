/**
 * Глобальное состояние приложения: тема, профиль, доступность backend.
 * Экраны читают это через хук useApp().
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api } from "./api.js";
import { getProfile, saveProfile } from "./store/profile.js";

const THEME_KEY = "aura.theme";

const AppContext = createContext(null);

export function useApp() {
  return useContext(AppContext);
}

export function AppProvider({ children }) {
  const [theme, setTheme] = useState(() =>
    localStorage.getItem(THEME_KEY) === "dark" ? "dark" : "light",
  );
  const [profile, setProfileState] = useState(() => getProfile());
  const [backend, setBackend] = useState({ checking: true, error: null });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((current) => {
      const next = current === "dark" ? "light" : "dark";
      localStorage.setItem(THEME_KEY, next);
      return next;
    });
  }, []);

  const refreshProfile = useCallback(() => {
    setProfileState(getProfile());
  }, []);

  const saveProfileAndRefresh = useCallback(
    (value) => {
      saveProfile(value);
      refreshProfile();
    },
    [refreshProfile],
  );

  const checkBackend = useCallback(async () => {
    setBackend({ checking: true, error: null });
    try {
      await api.health();
      setBackend({ checking: false, error: null });
    } catch (error) {
      setBackend({ checking: false, error });
    }
  }, []);

  useEffect(() => {
    checkBackend();
  }, [checkBackend]);

  const value = useMemo(
    () => ({
      theme,
      toggleTheme,
      profile,
      saveProfile: saveProfileAndRefresh,
      backend,
      checkBackend,
    }),
    [theme, toggleTheme, profile, saveProfileAndRefresh, backend, checkBackend],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}
