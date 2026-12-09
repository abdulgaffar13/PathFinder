import { apiRequest } from "./api";

export const authService = {
  register(payload) {
    return apiRequest("/api/auth/register", {
      method: "POST",
      body: payload,
      suppressAuthEvent: true,
    });
  },

  login(payload) {
    return apiRequest("/api/auth/login", {
      method: "POST",
      body: payload,
      suppressAuthEvent: true,
    });
  },

  logout() {
    return apiRequest("/api/auth/logout", {
      method: "POST",
      suppressAuthEvent: true,
    });
  },

  getCurrentUser() {
    return apiRequest("/api/auth/me", {
      method: "GET",
      timeoutMs: 25000,
      suppressAuthEvent: true,
    });
  },

  checkHealth() {
    return apiRequest("/api/health", {
      method: "GET",
      timeoutMs: 25000,
      suppressAuthEvent: true,
    });
  },
};
