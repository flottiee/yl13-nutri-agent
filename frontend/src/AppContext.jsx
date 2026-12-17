/**
 * Глобальное состояние приложения: тема, профиль, доступность backend.
 * Экраны читают это через хук useApp().
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import { api } from "./api.js";
import { useAuth } from "./auth/AuthContext.jsx";
import { loadJSON, saveJSON } from "./lib/storage.js";
import { createProfile } from "./store/profile.js";

const THEME_KEY = "aura.theme";
const SIDEBAR_KEY = "aura.sidebar.collapsed";

const MOBILE_QUERY = "(max-width: 860px)";

function isMobileViewport() {
  return (
    typeof window !== "undefined" && window.matchMedia(MOBILE_QUERY).matches
  );
}

const AppContext = createContext(null);
const EMPTY_PROFILE = createProfile();
const EMPTY_JOURNAL = [];

export function useApp() {
  return useContext(AppContext);
}

export function AppProvider({ children }) {
  const [theme, setTheme] = useState(() =>
    localStorage.getItem(THEME_KEY) === "dark" ? "dark" : "light",
  );
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    if (isMobileViewport()) return true;
    return localStorage.getItem(SIDEBAR_KEY) === "true";
  });
  const [account, setAccount] = useState(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [backend, setBackend] = useState({ checking: true, error: null });
  const { user, loading } = useAuth();
  const owner = user?.id;
  const active = !loading && owner && account?.owner === owner ? account : null;

  useEffect(() => {
    if (!owner || loading) {
      setAccount(null);
      return;
    }
    let active = true;
    setAccount(null);
    async function load() {
      try {
        const attempted = loadJSON("accountDataImported", false);
        const profile = attempted ? null : loadJSON("profile", null);
        const journal = attempted ? [] : loadJSON("journal", []);
        const imported = profile || journal.length > 0;
        const data = imported
          ? await api.importAccountData({ profile, journal })
          : await api.accountData();
        if (active) {
          if (imported) saveJSON("accountDataImported", true);
          setAccount({ owner, data });
        }
      } catch (error) {
        if (active) setAccount({ owner, error });
      }
    }
    load();
    return () => {
      active = false;
    };
  }, [owner, loading, loadAttempt]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    const mql = window.matchMedia(MOBILE_QUERY);
    const handleChange = (event) => {
      if (event.matches) {
        setSidebarCollapsed(true);
      } else {
        setSidebarCollapsed(localStorage.getItem(SIDEBAR_KEY) === "true");
      }
    };
    mql.addEventListener("change", handleChange);
    return () => mql.removeEventListener("change", handleChange);
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((current) => {
      const next = current === "dark" ? "light" : "dark";
      localStorage.setItem(THEME_KEY, next);
      return next;
    });
  }, []);

  const toggleSidebar = useCallback(() => {
    setSidebarCollapsed((current) => {
      const next = !current;
      localStorage.setItem(SIDEBAR_KEY, String(next));
      return next;
    });
  }, []);

  const retryAccount = useCallback(() => {
    setLoadAttempt((attempt) => attempt + 1);
  }, []);

  const updateAccount = useCallback(
    (update) => {
      setAccount((current) =>
        current?.owner === owner && current.data
          ? { owner, data: update(current.data) }
          : current,
      );
    },
    [owner],
  );

  const saveProfile = useCallback(
    async (value) => {
      const profile = await api.saveProfile(value);
      updateAccount((data) => ({ ...data, profile }));
    },
    [updateAccount],
  );

  const initializeProfile = useCallback(
    async (profile) => {
      const data = await api.importAccountData({ profile, journal: [] });
      updateAccount(() => data);
      return data.profile;
    },
    [updateAccount],
  );

  const applyJournalEntry = useCallback(
    (entry) => {
      updateAccount((data) => ({
        ...data,
        journal: [
          entry,
          ...data.journal.filter((item) => item.id !== entry.id),
        ].sort((a, b) => b.date.localeCompare(a.date)),
      }));
    },
    [updateAccount],
  );

  const addEntry = useCallback(
    async (value) => {
      const entry = await api.addJournalEntry(value);
      applyJournalEntry(entry);
      return entry;
    },
    [applyJournalEntry],
  );

  const removeEntry = useCallback(
    async (id) => {
      await api.removeJournalEntry(id);
      updateAccount((data) => ({
        ...data,
        journal: data.journal.filter((entry) => entry.id !== id),
      }));
    },
    [updateAccount],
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
      sidebarCollapsed,
      toggleSidebar,
      profile: active?.data?.profile ?? EMPTY_PROFILE,
      hasProfile: active?.data?.profile != null,
      journal: active?.data?.journal ?? EMPTY_JOURNAL,
      accountReady: Boolean(active?.data),
      accountError: active?.error,
      retryAccount,
      saveProfile,
      initializeProfile,
      addEntry,
      applyJournalEntry,
      removeEntry,
      backend,
      checkBackend,
    }),
    [
      theme,
      toggleTheme,
      sidebarCollapsed,
      toggleSidebar,
      active,
      retryAccount,
      saveProfile,
      initializeProfile,
      addEntry,
      applyJournalEntry,
      removeEntry,
      backend,
      checkBackend,
    ],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}
