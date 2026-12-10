import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { travelService } from "../services/travelService";
import { tripService } from "../services/tripService";

const TravelContext = createContext(null);

export const INITIAL_PREFERENCES = {
  starting_location: "",
  destination: "",
  preferred_destination_type: "heritage",
  start_date: "",
  end_date: "",
  travelers: 2,
  budget: 15000,
  budget_scope: "group",
  currency: "INR",
  travel_type: "couple",
  interests: ["Historical places", "Food and local culture"],
  accommodation_category: "standard",
  transport_ownership: "recommendations",
  transport_preferences: ["train", "flight"],
  explore_route_stopovers: true,
  include_vehicle_rental: false,
  vehicle_type_preference: "scooter",
  rental_duration_days: 2,
  rental_vehicles_count: 1,
  rental_pickup_location: "",
  rental_budget: 2000,
  rental_special_requirements: "",
  event_interests: ["Cultural festivals", "Food festivals"],
  accessibility_needs: "",
  dietary_preferences: "",
  save_plan: true,
  trip_title: "",
};

const INITIAL_SECTION_STATUSES = {
  transport: "idle",
  hotels: "idle",
  routes: "idle",
  climate: "idle",
  news: "idle",
  events: "idle",
  rentals: "idle",
};

export function TravelProvider({ children }) {
  const [preferences, setPreferences] = useState(INITIAL_PREFERENCES);
  const [generatedPlan, setGeneratedPlan] = useState(null);
  const [acceptedStopovers, setAcceptedStopovers] = useState({});
  const [generating, setGenerating] = useState(false);
  const [generationError, setGenerationError] = useState("");
  const [sectionStatuses, setSectionStatuses] = useState(INITIAL_SECTION_STATUSES);
  const [sectionErrors, setSectionErrors] = useState({});

  const activeRunRef = useRef(0);
  const mountedRef = useRef(true);
  const controllersRef = useRef({});
  const generatedPlanRef = useRef(null);

  const updateGeneratedPlan = useCallback((updater) => {
    setGeneratedPlan((prev) => {
      const next = typeof updater === "function" ? updater(prev) : updater;
      generatedPlanRef.current = next;
      return next;
    });
  }, []);

  const abortAllPhase2 = useCallback(() => {
    Object.values(controllersRef.current).forEach((ctrl) => {
      try {
        ctrl.abort();
      } catch {
        // ignore
      }
    });
    controllersRef.current = {};
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      abortAllPhase2();
    };
  }, [abortAllPhase2]);

  useEffect(() => {
    const handleExpired = () => {
      activeRunRef.current += 1;
      abortAllPhase2();
      if (mountedRef.current) {
        setGenerating(false);
      }
    };
    window.addEventListener("auth:expired", handleExpired);
    return () => window.removeEventListener("auth:expired", handleExpired);
  }, [abortAllPhase2]);

  const toggleStopover = (city, accepted) => {
    setAcceptedStopovers((prev) => ({ ...prev, [city]: accepted }));
  };

  const resetTravelState = useCallback(() => {
    activeRunRef.current += 1;
    abortAllPhase2();
    generatedPlanRef.current = null;
    setGeneratedPlan(null);
    setAcceptedStopovers({});
    setGenerationError("");
    setSectionStatuses(INITIAL_SECTION_STATUSES);
    setSectionErrors({});
  }, [abortAllPhase2]);

  useEffect(() => {
    const handleLogout = () => resetTravelState();
    window.addEventListener("auth:logout", handleLogout);
    return () => window.removeEventListener("auth:logout", handleLogout);
  }, [resetTravelState]);

  const fetchOptionalSection = useCallback(async (sectionKey, prefsPayload, runId) => {
    if (controllersRef.current[sectionKey]) {
      try {
        controllersRef.current[sectionKey].abort();
      } catch {
        // ignore
      }
    }
    const controller = new AbortController();
    controllersRef.current[sectionKey] = controller;

    if (mountedRef.current) {
      setSectionStatuses((prev) => ({ ...prev, [sectionKey]: "loading" }));
      setSectionErrors((prev) => ({ ...prev, [sectionKey]: "" }));
    }

    try {
      const opts = { signal: controller.signal };
      let res;
      if (sectionKey === "transport") {
        res = await travelService.compareTransport(prefsPayload, opts);
      } else if (sectionKey === "hotels") {
        res = await travelService.searchHotels(prefsPayload, opts);
      } else if (sectionKey === "routes") {
        res = await travelService.exploreRoute(prefsPayload, opts);
      } else if (sectionKey === "climate") {
        res = await travelService.getWeather(prefsPayload, opts);
      } else if (sectionKey === "news") {
        res = await travelService.getNews(prefsPayload, opts);
      } else if (sectionKey === "events") {
        res = await travelService.discoverEvents(prefsPayload, opts);
      } else if (sectionKey === "rentals") {
        res = await travelService.getRentals(prefsPayload, opts);
      } else {
        return;
      }

      if (!mountedRef.current || (runId !== undefined && activeRunRef.current !== runId)) {
        return;
      }

      const data = res?.data;
      if (!data || typeof data !== "object") {
        throw new Error(`Received invalid response format for ${sectionKey}.`);
      }

      updateGeneratedPlan((prev) => {
        if (!prev) return prev;
        if (sectionKey === "transport") {
          return {
            ...prev,
            transportation: data.availability || null,
            route_optimization: data.route_optimization || null,
          };
        }
        if (sectionKey === "hotels") {
          return {
            ...prev,
            accommodation: data.recommendations || null,
            hotel_details: data.hotel_details || null,
          };
        }
        if (sectionKey === "routes") {
          return { ...prev, route_exploration: data };
        }
        if (sectionKey === "climate") {
          return { ...prev, climate: data };
        }
        if (sectionKey === "news") {
          return { ...prev, news_impact: data };
        }
        if (sectionKey === "events") {
          return { ...prev, events: data };
        }
        if (sectionKey === "rentals") {
          return { ...prev, vehicle_rentals: data };
        }
        return prev;
      });

      const resolvedStatus =
        data?.status === "unavailable" || data?.forecast_status === "unavailable"
          ? "unavailable"
          : "completed";
      setSectionStatuses((prev) => ({ ...prev, [sectionKey]: resolvedStatus }));
    } catch (err) {
      if (
        controller.signal.aborted ||
        !mountedRef.current ||
        (runId !== undefined && activeRunRef.current !== runId)
      ) {
        return;
      }
      setSectionStatuses((prev) => ({ ...prev, [sectionKey]: "failed" }));
      setSectionErrors((prev) => ({
        ...prev,
        [sectionKey]: err?.message || `Failed to load ${sectionKey}.`,
      }));
    }
  }, [updateGeneratedPlan]);

  const runPhase2Recommendations = useCallback(
    async (corePlan, rawPayload) => {
      abortAllPhase2();
      const runId = ++activeRunRef.current;
      if (corePlan && !generatedPlanRef.current) {
        generatedPlanRef.current = corePlan;
      }
      const resolvedPrefs = {
        ...(rawPayload || {}),
        ...(corePlan?.preferences || {}),
        destination: corePlan?.selected_destination || corePlan?.preferences?.destination || "",
      };

      const sections = ["hotels", "transport", "routes", "climate", "news", "events", "rentals"];
      setSectionStatuses(
        sections.reduce((acc, k) => ({ ...acc, [k]: "loading" }), {})
      );
      setSectionErrors({});

      await Promise.allSettled(
        sections.map((key) => fetchOptionalSection(key, resolvedPrefs, runId))
      );

      if (!mountedRef.current || activeRunRef.current !== runId) {
        return;
      }
      const latestPlan = generatedPlanRef.current;
      const savedTripId = latestPlan?.saved_trip_id;
      if (savedTripId) {
        try {
          await tripService.updateTrip(savedTripId, {
            preferences: latestPlan.preferences,
            plan: latestPlan,
            sync_in_place: true,
            change_note: "Phase 2 agent enrichment completed",
          });
        } catch {
          // Non-fatal: in-memory plan remains available on screen
        }
      }
    },
    [abortAllPhase2, fetchOptionalSection]
  );

  const retryOptionalSection = useCallback(
    (sectionKey) => {
      if (!generatedPlan?.preferences) return;
      const runId = activeRunRef.current;
      const prefsPayload = {
        ...generatedPlan.preferences,
        destination: generatedPlan.selected_destination || generatedPlan.preferences.destination,
      };
      fetchOptionalSection(sectionKey, prefsPayload, runId);
    },
    [generatedPlan, fetchOptionalSection]
  );

  return (
    <TravelContext.Provider
      value={{
        preferences,
        setPreferences,
        generatedPlan,
        setGeneratedPlan: updateGeneratedPlan,
        acceptedStopovers,
        toggleStopover,
        generating,
        setGenerating,
        generationError,
        setGenerationError,
        sectionStatuses,
        setSectionStatuses,
        sectionErrors,
        runPhase2Recommendations,
        retryOptionalSection,
        resetTravelState,
      }}
    >
      {children}
    </TravelContext.Provider>
  );
}

export function useTravel() {
  const ctx = useContext(TravelContext);
  if (!ctx) {
    throw new Error("useTravel must be used inside TravelProvider");
  }
  return ctx;
}
