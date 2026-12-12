/**
 * Состояние авторизации: текущий пользователь и операции входа/выхода.
 * Хранилище аккаунтов инкапсулировано в auth/authApi.js — при подключении
 * backend-аутентификации меняется только он.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import { authApi } from "./authApi.js";
import { setStorageScope } from "../lib/storage.js";
import { createProfile, saveProfile } from "../store/profile.js";

const AuthContext = createContext(null);

export function useAuth() {
  return useContext(AuthContext);
}

export function AuthProvider({ children }) {
  // Восстанавливаем сессию до первого рендера детей и сразу задаём область
  // localStorage по пользователю: профиль, прогресс и последний диалог
  // каждого аккаунта читаются из своих данных.
  const [user, setUser] = useState(() => {
    const restored = authApi.currentUser();
    setStorageScope(restored?.id ?? null);
    return restored;
  });

  useEffect(() => {
    setStorageScope(user?.id ?? null);
  }, [user]);

  const login = useCallback(async (credentials) => {
    const next = await authApi.login(credentials);
    setStorageScope(next.id);
    setUser(next);
    return next;
  }, []);

  const register = useCallback(async (data) => {
    const next = await authApi.register(data);
    setStorageScope(next.id);
    // Профиль нового аккаунта — только введённые при регистрации данные.
    // КБЖУ и план тренировок появятся после согласования с AI-агентами.
    saveProfile(createProfile(data));
    setUser(next);
    return next;
  }, []);

  const logout = useCallback(() => {
    authApi.logout();
    setStorageScope(null);
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, isAuthenticated: Boolean(user), login, register, logout }),
    [user, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
