import { apiRequest } from "./api";

export const travelService = {
  generatePlan(preferences, opts = {}) {
    return apiRequest("/api/travel/generate", {
      method: "POST",
      body: preferences,
      timeoutMs: 90000,
      signal: opts.signal,
    });
  },

  generateCorePlan(preferences, opts = {}) {
    return apiRequest("/api/travel/generate/core", {
      method: "POST",
      body: preferences,
      timeoutMs: 90000,
      signal: opts.signal,
    });
  },

  recommendDestinations(preferences, opts = {}) {
    return apiRequest("/api/travel/destinations", {
      method: "POST",
      body: preferences,
      signal: opts.signal,
    });
  },

  generateItinerary(preferences, opts = {}) {
    return apiRequest("/api/travel/itinerary", {
      method: "POST",
      body: preferences,
      signal: opts.signal,
    });
  },

  calculateBudget(preferences, opts = {}) {
    return apiRequest("/api/travel/budget", {
      method: "POST",
      body: preferences,
      signal: opts.signal,
    });
  },

  compareTransport(preferences, opts = {}) {
    return apiRequest("/api/travel/transport", {
      method: "POST",
      body: preferences,
      timeoutMs: 45000,
      signal: opts.signal,
    });
  },

  searchHotels(preferences, opts = {}) {
    return apiRequest("/api/travel/hotels", {
      method: "POST",
      body: preferences,
      timeoutMs: 45000,
      signal: opts.signal,
    });
  },

  exploreRoute(preferences, opts = {}) {
    return apiRequest("/api/travel/route-exploration", {
      method: "POST",
      body: preferences,
      timeoutMs: 45000,
      signal: opts.signal,
    });
  },

  discoverEvents(preferences, opts = {}) {
    return apiRequest("/api/travel/events", {
      method: "POST",
      body: preferences,
      timeoutMs: 40000,
      signal: opts.signal,
    });
  },

  getWeather(preferences, opts = {}) {
    return apiRequest("/api/travel/weather", {
      method: "POST",
      body: preferences,
      timeoutMs: 40000,
      signal: opts.signal,
    });
  },

  getNews(preferences, opts = {}) {
    return apiRequest("/api/travel/news", {
      method: "POST",
      body: preferences,
      timeoutMs: 40000,
      signal: opts.signal,
    });
  },

  getRentals(preferences, opts = {}) {
    return apiRequest("/api/travel/rentals", {
      method: "POST",
      body: preferences,
      timeoutMs: 40000,
      signal: opts.signal,
    });
  },

  searchRentals(payload, opts = {}) {
    return apiRequest("/api/travel/rentals/search", {
      method: "POST",
      body: payload,
      timeoutMs: 20000,
      signal: opts.signal,
    });
  },

  getRentalHistory(opts = {}) {
    return apiRequest("/api/travel/rentals/history", {
      timeoutMs: 15000,
      signal: opts.signal,
    });
  },

  queryRag(payload, opts = {}) {
    return apiRequest("/api/rag/query", {
      method: "POST",
      body: payload,
      signal: opts.signal,
    });
  },
};
