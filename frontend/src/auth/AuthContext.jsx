import { createContext, useCallback, useContext, useEffect, useState } from "react";

import { authApi } from "./authApi.js";
import { setStorageScope } from "../lib/storage.js";

const AuthContext = createContext(null);

export function useAuth() {
  return useContext(AuthContext);
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const account = await authApi.currentUser();
      setStorageScope(account?.id ?? null);
      setUser(account);
    } catch (failure) {
      setError(failure);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    window.addEventListener("nutri-session-expired", refresh);
    return () => window.removeEventListener("nutri-session-expired", refresh);
  }, [refresh]);

  async function logout() {
    await authApi.logout();
    setStorageScope(null);
    setUser(null);
  }

  return (
    <AuthContext.Provider value={{
      user, isAuthenticated: Boolean(user), loading, error, refresh,
      login: authApi.login, logout,
    }}>
      {children}
    </AuthContext.Provider>
  );
}
