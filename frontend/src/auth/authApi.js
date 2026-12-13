import { request, setCsrfToken } from "../api.js";

export const authApi = {
  async currentUser() {
    try {
      const account = await request("/auth/me");
      setCsrfToken(account.csrf_token);
      return { id: account.user_id };
    } catch (error) {
      if (error.status === 401 && !error.basicChallenge) return null;
      throw error;
    }
  },

  login() {
    window.location.assign("/auth/login");
  },

  async logout() {
    try {
      await request("/auth/logout", { method: "POST" });
    } catch (error) {
      if (error.status !== 401 || error.basicChallenge) throw error;
    }
    setCsrfToken(null);
  },
};
