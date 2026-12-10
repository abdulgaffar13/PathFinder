import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  BedDouble,
  BookmarkPlus,
  Calendar,
  Car,
  CheckCircle2,
  CloudRain,
  Compass,
  Info,
  Loader2,
  Newspaper,
  RefreshCw,
  Route,
  Sparkles,
  Ticket,
  Train,
  Wallet,
} from "lucide-react";
import BudgetBreakdown from "../components/BudgetBreakdown";
import ClimateAlerts from "../components/ClimateAlerts";
import DashboardLayout from "../components/DashboardLayout";
import DestinationCard from "../components/DestinationCard";
import DestinationEvents from "../components/DestinationEvents";
import ErrorBoundary from "../components/ErrorBoundary";
import ErrorMessage from "../components/ErrorMessage";
import HotelComparison from "../components/HotelComparison";
import Itinerary from "../components/Itinerary";
import Loading from "../components/Loading";
import RouteExplorer from "../components/RouteExplorer";
import TransportComparison from "../components/TransportComparison";
import TravelNews from "../components/TravelNews";
import VehicleRental from "../components/VehicleRental";
import { useTravel } from "../context/TravelContext";
import { tripService } from "../services/tripService";
import { safeArray, safeText } from "../utils/formatters";

const TABS = [
  { id: "itinerary", label: "Itinerary", icon: Calendar, phase: 1 },
  { id: "budget", label: "Budget", icon: Wallet, phase: 1 },
  { id: "overview", label: "Destinations", icon: Compass, phase: 1 },
  { id: "transport", label: "Transport", icon: Train, phase: 2, statusKey: "transport" },
  { id: "hotels", label: "Hotels", icon: BedDouble, phase: 2, statusKey: "hotels" },
  { id: "routes", label: "Route Stopovers", icon: Route, phase: 2, statusKey: "routes" },
  { id: "climate", label: "Weather", icon: CloudRain, phase: 2, statusKey: "climate" },
  { id: "news", label: "News", icon: Newspaper, phase: 2, statusKey: "news" },
  { id: "events", label: "Events", icon: Ticket, phase: 2, statusKey: "events" },
  { id: "rentals", label: "Rentals", icon: Car, phase: 2, statusKey: "rentals" },
];

const AGENT_STATUS_BADGES = [
  { key: "core", label: "Core Plan (Dest / Itinerary / Budget)", isCore: true },
  { key: "transport", label: "Transport & Route" },
  { key: "hotels", label: "Hotels" },
  { key: "routes", label: "Stopovers" },
  { key: "climate", label: "Weather" },
  { key: "news", label: "News" },
  { key: "events", label: "Events" },
  { key: "rentals", label: "Rentals" },
];

function StatusPill({ status, label, onRetry }) {
  if (status === "loading") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-1 text-[11px] font-semibold text-sky-800">
        <Loader2 className="h-3 w-3 animate-spin" />
        {label}: Loading
      </span>
    );
  }
  if (status === "completed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800">
        <CheckCircle2 className="h-3 w-3" />
        {label}: Ready
      </span>
    );
  }
  if (status === "unavailable") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-800">
        <Info className="h-3 w-3" />
        {label}: Unavailable
      </span>
    );
  }
  if (status === "failed") {
    return (
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex items-center gap-1 rounded-full border border-red-200 bg-red-50 px-2.5 py-1 text-[11px] font-semibold text-red-700 hover:bg-red-100"
        title={`Retry ${label}`}
      >
        <RefreshCw className="h-3 w-3" />
        {label}: Failed (Retry)
      </button>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600">
      {label}: Pending
    </span>
  );
}

export default function TravelResults() {
  const {
    generatedPlan,
    setGeneratedPlan,
    acceptedStopovers,
    toggleStopover,
    sectionStatuses,
    sectionErrors,
    retryOptionalSection,
  } = useTravel();
  const [activeTab, setActiveTab] = useState("itinerary");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [savedTripId, setSavedTripId] = useState(generatedPlan?.saved_trip_id || "");
  const navigate = useNavigate();

  if (!generatedPlan) {
    return (
      <DashboardLayout>
        <div className="card-surface p-10 text-center">
          <Sparkles className="mx-auto h-10 w-10 text-tealbrand-600" />
          <h1 className="mt-3 text-xl font-bold text-navy-900">No active AI travel plan yet</h1>
          <p className="mt-1 text-sm text-slate-600">
            Submit your travel preferences to coordinate our 13-agent planning pipeline, or open
            a saved trip from My Trips.
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-3">
            <Link to="/plan-trip" className="btn-primary">
              Plan a New Trip
            </Link>
            <Link to="/trips" className="btn-outline">
              Open Saved Trips
            </Link>
          </div>
        </div>
      </DashboardLayout>
    );
  }

  const currency = generatedPlan.preferences?.currency || "INR";
  const currentSavedId = savedTripId || generatedPlan.saved_trip_id;
  const anyPhase2Loading = Object.values(sectionStatuses).some((s) => s === "loading");

  const getSectionState = (key) => {
    const s = sectionStatuses[key];
    if (s && s !== "idle") return s;
    if (key === "transport" && generatedPlan.transportation) return "completed";
    if (key === "hotels" && (generatedPlan.accommodation || generatedPlan.hotel_details))
      return "completed";
    if (key === "routes" && generatedPlan.route_exploration) return "completed";
    if (key === "climate" && generatedPlan.climate) {
      return generatedPlan.climate.forecast_status === "unavailable" ? "unavailable" : "completed";
    }
    if (key === "news" && generatedPlan.news_impact) {
      return generatedPlan.news_impact.status === "unavailable" ? "unavailable" : "completed";
    }
    if (key === "events" && generatedPlan.events) {
      return generatedPlan.events.status === "unavailable" ? "unavailable" : "completed";
    }
    if (key === "rentals" && generatedPlan.vehicle_rentals) return "completed";
    return "idle";
  };

  const handleSaveTrip = async () => {
    setSaving(true);
    setSaveError("");
    try {
      const res = await tripService.createTrip({
        title:
          generatedPlan.preferences?.trip_title ||
          `${generatedPlan.preferences?.starting_location} to ${generatedPlan.selected_destination}`,
        preferences: generatedPlan.preferences,
        plan: generatedPlan,
        change_note: "Saved from AI Travel Results",
      });
      const newId = res.trip?.trip_id;
      setSavedTripId(newId);
      setGeneratedPlan((prev) => ({ ...(prev || generatedPlan), saved_trip_id: newId }));
    } catch (err) {
      setSaveError(err.message || "Could not save travel plan.");
    } finally {
      setSaving(false);
    }
  };

  const renderPhase2Section = (key, label, content) => {
    const status = getSectionState(key);
    if (status === "loading") {
      return <Loading message={`Loading ${label} recommendations...`} />;
    }
    if (status === "failed") {
      return (
        <ErrorMessage
          title={`${label} agent failed`}
          message={sectionErrors[key] || `Could not retrieve ${label} recommendations.`}
          onRetry={() => retryOptionalSection(key)}
        />
      );
    }
    if (status === "idle") {
      return (
        <div className="card-surface flex flex-wrap items-center justify-between gap-3 p-6">
          <p className="text-sm text-slate-600">{label} has not been loaded yet.</p>
          <button
            type="button"
            onClick={() => retryOptionalSection(key)}
            className="btn-outline text-xs"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Load {label}
          </button>
        </div>
      );
    }
    return content;
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Executive Header */}
        <div className="card-surface p-6">
          <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
            <div>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-tealbrand-50 px-3 py-1 text-xs font-semibold text-tealbrand-700">
                <Sparkles className="h-3.5 w-3.5" />
                {anyPhase2Loading
                  ? "Phase 1 Ready • Loading Additional Agents..."
                  : `Coordinated Plan • ${generatedPlan.selected_destination}`}
              </span>
              <h1 className="mt-2 text-2xl font-bold text-navy-900 sm:text-3xl">
                {generatedPlan.preferences?.starting_location} →{" "}
                {generatedPlan.selected_destination} ({generatedPlan.preferences?.duration_days} Days)
              </h1>
              <p className="mt-2 text-sm leading-relaxed text-slate-600">
                {generatedPlan.executive_summary}
              </p>
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-3">
              {currentSavedId ? (
                <button
                  type="button"
                  onClick={() => navigate(`/trips/${currentSavedId}`)}
                  className="btn-secondary"
                >
                  <CheckCircle2 className="h-4 w-4" />
                  View Saved Trip
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSaveTrip}
                  disabled={saving}
                  className="btn-secondary"
                >
                  <BookmarkPlus className="h-4 w-4" />
                  {saving ? "Saving..." : "Save Trip"}
                </button>
              )}
              <Link to="/plan-trip" className="btn-outline">
                Modify Preferences
              </Link>
            </div>
          </div>

          {saveError && (
            <div className="mt-4">
              <ErrorMessage title="Save failed" message={saveError} />
            </div>
          )}

          {/* Authentic Multi-Agent Progress Status */}
          <div className="mt-5 border-t border-slate-100 pt-4">
            <p className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">
              Agent Execution Status
            </p>
            <div className="flex flex-wrap gap-2">
              {AGENT_STATUS_BADGES.map((item) => {
                const status = item.isCore ? "completed" : getSectionState(item.key);
                return (
                  <StatusPill
                    key={item.key}
                    status={status}
                    label={item.label}
                    onRetry={item.isCore ? undefined : () => retryOptionalSection(item.key)}
                  />
                );
              })}
            </div>
          </div>

          {safeArray(generatedPlan.conflicts_and_resolutions).length > 0 && (
            <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50/70 p-4">
              <p className="flex items-center gap-1.5 text-xs font-bold uppercase text-amber-900">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                Coordinator Checks & Conflict Resolutions
              </p>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-amber-900">
                {safeArray(generatedPlan.conflicts_and_resolutions).map((note, idx) => (
                  <li key={idx}>{safeText(note)}</li>
                ))}
              </ul>
            </div>
          )}
        </div>

        {/* Section Tabs with Real Status Indicators */}
        <div className="flex gap-2 overflow-x-auto pb-1">
          {TABS.map((t) => {
            const Icon = t.icon;
            const active = activeTab === t.id;
            const st = t.statusKey ? getSectionState(t.statusKey) : "completed";
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setActiveTab(t.id)}
                className={`inline-flex shrink-0 items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition ${
                  active
                    ? "bg-navy-800 text-white shadow-sm"
                    : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                <Icon className="h-4 w-4" />
                <span>{t.label}</span>
                {st === "loading" && <Loader2 className="h-3 w-3 animate-spin text-tealbrand-500" />}
                {st === "failed" && (
                  <span className="h-2 w-2 rounded-full bg-red-500" aria-label="failed" />
                )}
              </button>
            );
          })}
        </div>

        {/* Phase 1 Core Tabs */}
        {activeTab === "itinerary" && (
          <ErrorBoundary title="Itinerary rendering error">
            <Itinerary itinerary={generatedPlan.itinerary} currency={currency} />
          </ErrorBoundary>
        )}

        {activeTab === "budget" && (
          <ErrorBoundary title="Budget rendering error">
            <BudgetBreakdown budget={generatedPlan.budget} />
          </ErrorBoundary>
        )}

        {activeTab === "overview" && (
          <ErrorBoundary title="Destination overview error">
            <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
              {safeArray(generatedPlan.destinations?.recommendations).map((dest, idx) => (
                <DestinationCard
                  key={dest?.city || idx}
                  destination={dest}
                  isSelected={
                    safeText(dest?.city).toLowerCase() ===
                    safeText(generatedPlan.selected_destination).toLowerCase()
                  }
                  currency={currency}
                />
              ))}
            </div>
          </ErrorBoundary>
        )}

        {/* Phase 2 Progressive Tabs (isolated by ErrorBoundary + retry) */}
        {activeTab === "transport" &&
          renderPhase2Section(
            "transport",
            "Transportation",
            <ErrorBoundary
              title="Transportation section failed to render"
              onRetry={() => retryOptionalSection("transport")}
            >
              <TransportComparison
                routeOptimization={generatedPlan.route_optimization}
                transportation={generatedPlan.transportation}
                currency={currency}
              />
            </ErrorBoundary>
          )}

        {activeTab === "hotels" &&
          renderPhase2Section(
            "hotels",
            "Accommodation",
            <ErrorBoundary
              title="Hotel section failed to render"
              onRetry={() => retryOptionalSection("hotels")}
            >
              <HotelComparison
                accommodation={generatedPlan.accommodation}
                hotelDetails={generatedPlan.hotel_details}
                currency={currency}
              />
            </ErrorBoundary>
          )}

        {activeTab === "routes" &&
          renderPhase2Section(
            "routes",
            "Route Stopovers",
            <ErrorBoundary
              title="Route stopovers failed to render"
              onRetry={() => retryOptionalSection("routes")}
            >
              <RouteExplorer
                routeExploration={generatedPlan.route_exploration}
                acceptedStopovers={acceptedStopovers}
                onToggleStopover={toggleStopover}
                currency={currency}
              />
            </ErrorBoundary>
          )}

        {activeTab === "climate" &&
          renderPhase2Section(
            "climate",
            "Weather & Climate",
            <ErrorBoundary
              title="Weather section failed to render"
              onRetry={() => retryOptionalSection("climate")}
            >
              <ClimateAlerts climate={generatedPlan.climate} />
            </ErrorBoundary>
          )}

        {activeTab === "news" &&
          renderPhase2Section(
            "news",
            "Travel News",
            <ErrorBoundary
              title="Travel news section failed to render"
              onRetry={() => retryOptionalSection("news")}
            >
              <TravelNews newsImpact={generatedPlan.news_impact} />
            </ErrorBoundary>
          )}

        {activeTab === "events" &&
          renderPhase2Section(
            "events",
            "Destination Events",
            <ErrorBoundary
              title="Events section failed to render"
              onRetry={() => retryOptionalSection("events")}
            >
              <DestinationEvents eventsData={generatedPlan.events} currency={currency} />
            </ErrorBoundary>
          )}

        {activeTab === "rentals" &&
          renderPhase2Section(
            "rentals",
            "Vehicle Rentals",
            <ErrorBoundary
              title="Vehicle rental section failed to render"
              onRetry={() => retryOptionalSection("rentals")}
            >
              <VehicleRental
                rentals={generatedPlan.vehicle_rentals}
                currency={currency}
                preferences={generatedPlan.preferences}
                tripId={savedTripId || generatedPlan.saved_trip_id || null}
              />
            </ErrorBoundary>
          )}
      </div>
    </DashboardLayout>
  );
}
