import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";

import { setCsrfToken } from "../api.js";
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
  const revision = useRef(0);

  const applyAccount = useCallback((account) => {
    setCsrfToken(account?.csrf_token ?? null);
    setStorageScope(account?.user_id ?? null);
    setUser(account ? { id: account.user_id } : null);
  }, []);

  const refresh = useCallback(async () => {
    const request = ++revision.current;
    setLoading(true);
    setError(null);
    try {
      const account = await authApi.currentUser();
      if (request === revision.current) applyAccount(account);
    } catch (failure) {
      if (request === revision.current) {
        applyAccount(null);
        setError(failure);
      }
    } finally {
      if (request === revision.current) setLoading(false);
    }
  }, [applyAccount]);

  useEffect(() => {
    refresh();
    window.addEventListener("nutri-session-expired", refresh);
    return () => {
      revision.current += 1;
      window.removeEventListener("nutri-session-expired", refresh);
    };
  }, [refresh]);

  async function logout() {
    await authApi.logout();
    revision.current += 1;
    applyAccount(null);
    setError(null);
    setLoading(false);
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: Boolean(user),
        loading,
        error,
        refresh,
        login: authApi.login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
