import { useState } from "react";
import { Calendar, Edit3, History, MapPin, Save, Sparkles, X } from "lucide-react";
import { formatCurrency, formatDate, formatDateTime, safeText } from "../utils/formatters";
import BudgetBreakdown from "./BudgetBreakdown";
import ClimateAlerts from "./ClimateAlerts";
import DestinationEvents from "./DestinationEvents";
import ErrorBoundary from "./ErrorBoundary";
import ErrorMessage from "./ErrorMessage";
import HotelComparison from "./HotelComparison";
import Itinerary from "./Itinerary";
import RouteExplorer from "./RouteExplorer";
import TransportComparison from "./TransportComparison";
import TravelNews from "./TravelNews";
import VehicleRental from "./VehicleRental";

export default function SavedTripDetails({
  tripData,
  versions = [],
  selectedVersion,
  onSelectVersion,
  onUpdateTrip,
  onRegenerateTrip,
  updating = false,
  updateError = "",
}) {
  const [editing, setEditing] = useState(false);
  const [activeTab, setActiveTab] = useState("itinerary");

  const trip = tripData?.trip;
  const activePlan = selectedVersion ? selectedVersion.plan : tripData?.plan || {};
  const prefs = (selectedVersion ? selectedVersion.preferences : trip?.preferences) || {};

  const [editForm, setEditForm] = useState({
    title: trip?.title || "",
    destination_city: trip?.destination_city || "",
    start_date: trip?.start_date || "",
    end_date: trip?.end_date || "",
    budget: trip?.budget_total || 20000,
    travelers: trip?.travelers_count || 1,
    accommodation_category: prefs.accommodation_category || "standard",
    change_note: "",
  });

  if (!trip) return null;

  const currency = trip.currency || "INR";

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    const ok = await onUpdateTrip({
      title: editForm.title.trim(),
      destination_city: editForm.destination_city.trim(),
      change_note: editForm.change_note.trim() || "Updated trip preferences",
      preferences: {
        ...prefs,
        destination: editForm.destination_city.trim(),
        start_date: editForm.start_date,
        end_date: editForm.end_date,
        budget: Number(editForm.budget),
        travelers: Number(editForm.travelers),
        accommodation_category: editForm.accommodation_category,
      },
    });
    if (ok) setEditing(false);
  };

  const handleRegenerate = async () => {
    const ok = await onRegenerateTrip({
      ...prefs,
      destination: editForm.destination_city.trim() || trip.destination_city,
      start_date: editForm.start_date || trip.start_date,
      end_date: editForm.end_date || trip.end_date,
      budget: Number(editForm.budget || trip.budget_total),
      travelers: Number(editForm.travelers || trip.travelers_count),
      accommodation_category: editForm.accommodation_category,
      trip_title: editForm.title.trim() || trip.title,
    });
    if (ok) setEditing(false);
  };

  const tabs = [
    { id: "itinerary", label: "Itinerary" },
    { id: "budget", label: "Budget" },
    { id: "transport", label: "Transport" },
    { id: "hotels", label: "Hotels" },
    { id: "routes", label: "Stopovers" },
    { id: "climate", label: "Weather" },
    { id: "news", label: "News" },
    { id: "events", label: "Events" },
    { id: "rentals", label: "Rentals" },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="card-surface p-6">
        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-navy-800 px-3 py-1 text-xs font-semibold text-white">
                Version{" "}
                {selectedVersion
                  ? selectedVersion.version_number
                  : trip.current_version_number}
              </span>
              {selectedVersion && (
                <button
                  type="button"
                  onClick={() => onSelectVersion(null)}
                  className="text-xs font-semibold text-tealbrand-600 hover:underline"
                >
                  Return to latest version
                </button>
              )}
            </div>

            <h1 className="mt-2 text-2xl font-bold text-navy-900">{trip.title}</h1>
            <div className="mt-2 flex flex-wrap gap-4 text-xs text-slate-600">
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5 text-tealbrand-600" />
                {trip.starting_location} → {trip.destination_city}
              </span>
              <span className="inline-flex items-center gap-1">
                <Calendar className="h-3.5 w-3.5 text-tealbrand-600" />
                {formatDate(trip.start_date)} – {formatDate(trip.end_date)} ({trip.duration_days}d)
              </span>
              <span>
                {trip.travelers_count} traveler(s) • Budget:{" "}
                <strong>{formatCurrency(trip.budget_total, currency)}</strong>
              </span>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setEditing((v) => !v)}
            className="btn-outline shrink-0"
          >
            {editing ? <X className="h-4 w-4" /> : <Edit3 className="h-4 w-4" />}
            {editing ? "Close Editor" : "Edit Preferences / Update"}
          </button>
        </div>

        {activePlan.executive_summary && (
          <p className="mt-4 rounded-xl bg-slate-50 p-4 text-sm text-slate-700">
            {activePlan.executive_summary}
          </p>
        )}
      </div>

      {/* Edit Form */}
      {editing && (
        <form onSubmit={handleSaveEdit} className="card-surface space-y-4 border-tealbrand-500/40 p-6">
          <h2 className="text-lg font-bold text-navy-900">
            Update Trip (Preserves Current Version in History)
          </h2>
          {updateError && <ErrorMessage title="Update failed" message={updateError} />}

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">Trip Title</label>
              <input
                type="text"
                value={editForm.title}
                onChange={(e) => setEditForm((f) => ({ ...f, title: e.target.value }))}
                className="input-field"
                required
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">Destination</label>
              <input
                type="text"
                value={editForm.destination_city}
                onChange={(e) => setEditForm((f) => ({ ...f, destination_city: e.target.value }))}
                className="input-field"
                required
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Accommodation Tier
              </label>
              <select
                value={editForm.accommodation_category}
                onChange={(e) =>
                  setEditForm((f) => ({ ...f, accommodation_category: e.target.value }))
                }
                className="input-field"
              >
                <option value="budget">Budget</option>
                <option value="standard">Standard</option>
                <option value="premium">Premium</option>
                <option value="family">Family-friendly</option>
                <option value="group">Group</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">Start Date</label>
              <input
                type="date"
                value={editForm.start_date}
                onChange={(e) => setEditForm((f) => ({ ...f, start_date: e.target.value }))}
                className="input-field"
                required
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">End Date</label>
              <input
                type="date"
                value={editForm.end_date}
                onChange={(e) => setEditForm((f) => ({ ...f, end_date: e.target.value }))}
                className="input-field"
                required
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Budget ({currency})
              </label>
              <input
                type="number"
                min={500}
                value={editForm.budget}
                onChange={(e) => setEditForm((f) => ({ ...f, budget: e.target.value }))}
                className="input-field"
                required
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">Travelers</label>
              <input
                type="number"
                min={1}
                max={30}
                value={editForm.travelers}
                onChange={(e) => setEditForm((f) => ({ ...f, travelers: e.target.value }))}
                className="input-field"
                required
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Version Change Note
              </label>
              <input
                type="text"
                value={editForm.change_note}
                onChange={(e) => setEditForm((f) => ({ ...f, change_note: e.target.value }))}
                placeholder="e.g. Increased budget and shifted dates"
                className="input-field"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-3 pt-2">
            <button type="submit" disabled={updating} className="btn-primary">
              <Save className="h-4 w-4" />
              {updating ? "Saving New Version..." : "Save Metadata Changes"}
            </button>
            <button
              type="button"
              onClick={handleRegenerate}
              disabled={updating}
              className="btn-secondary"
            >
              <Sparkles className="h-4 w-4" />
              {updating ? "Regenerating..." : "Re-run AI Agents & Save New Version"}
            </button>
          </div>
        </form>
      )}

      {/* Historical Versions */}
      <div className="card-surface p-5">
        <h2 className="flex items-center gap-2 text-sm font-bold uppercase tracking-wider text-slate-600">
          <History className="h-4 w-4 text-tealbrand-600" />
          Plan Version History ({versions.length})
        </h2>
        <div className="mt-3 flex flex-wrap gap-2">
          {versions.map((v) => {
            const isActive = selectedVersion
              ? selectedVersion.version_id === v.version_id
              : v.version_id === trip.current_version_id;
            return (
              <button
                key={v.version_id}
                type="button"
                onClick={() => onSelectVersion(v.version_id)}
                className={`rounded-xl border px-3.5 py-2 text-left text-xs transition ${
                  isActive
                    ? "border-navy-800 bg-navy-800 text-white"
                    : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <span className="block font-bold">
                  v{v.version_number} — {v.change_note || "Snapshot"}
                </span>
                <span className="block text-[10px] opacity-80">{formatDateTime(v.created_at)}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Plan Tabs */}
      <div className="flex gap-2 overflow-x-auto pb-1">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`shrink-0 rounded-xl px-4 py-2 text-xs font-semibold transition ${
              activeTab === t.id
                ? "bg-navy-800 text-white"
                : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <ErrorBoundary title="Unable to render this trip section">
        {activeTab === "itinerary" && (
          <Itinerary itinerary={activePlan?.itinerary} currency={currency} />
        )}
        {activeTab === "budget" && <BudgetBreakdown budget={activePlan?.budget} />}
        {activeTab === "transport" && (
          <TransportComparison
            routeOptimization={activePlan?.route_optimization}
            transportation={activePlan?.transportation}
            currency={currency}
          />
        )}
        {activeTab === "hotels" && (
          <HotelComparison
            accommodation={activePlan?.accommodation}
            hotelDetails={activePlan?.hotel_details}
            currency={currency}
          />
        )}
        {activeTab === "routes" && (
          <RouteExplorer routeExploration={activePlan?.route_exploration} currency={currency} />
        )}
        {activeTab === "climate" && <ClimateAlerts climate={activePlan?.climate} />}
        {activeTab === "news" && <TravelNews newsImpact={activePlan?.news_impact} />}
        {activeTab === "events" && (
          <DestinationEvents eventsData={activePlan?.events} currency={currency} />
        )}
        {activeTab === "rentals" && (
          <VehicleRental
            rentals={activePlan?.vehicle_rentals}
            currency={currency}
            preferences={prefs}
            tripId={trip.trip_id}
          />
        )}
      </ErrorBoundary>
    </div>
  );
}
