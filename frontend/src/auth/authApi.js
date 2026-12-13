import { request } from "../api.js";

export const authApi = {
  async currentUser() {
    try {
      return await request("/auth/me");
    } catch (error) {
      if (error.status === 401 && !error.basicChallenge) {
        return null;
      }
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
  },
};
