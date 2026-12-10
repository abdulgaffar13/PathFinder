import { useEffect, useState } from "react";
import { CheckCircle2, Save, UserCircle } from "lucide-react";
import ErrorMessage from "./ErrorMessage";

export default function UserProfile({ profileData, onSave, saving = false, error = "" }) {
  const user = profileData?.user || {};
  const prefs = profileData?.preferences || {};

  const [form, setForm] = useState({
    full_name: user.full_name || "",
    home_city: user.home_city || "",
    preferred_currency: user.preferred_currency || "INR",
    preferred_travel_style: prefs.preferred_travel_style || "balanced",
    preferred_accommodation: prefs.preferred_accommodation || "standard",
    preferred_transport: prefs.preferred_transport || "train",
    dietary_preferences: prefs.dietary_preferences || "",
    accessibility_needs: prefs.accessibility_needs || "",
    interestsText: (prefs.interests || []).join(", "),
  });
  const [savedBanner, setSavedBanner] = useState(false);

  useEffect(() => {
    setForm({
      full_name: user.full_name || "",
      home_city: user.home_city || "",
      preferred_currency: user.preferred_currency || "INR",
      preferred_travel_style: prefs.preferred_travel_style || "balanced",
      preferred_accommodation: prefs.preferred_accommodation || "standard",
      preferred_transport: prefs.preferred_transport || "train",
      dietary_preferences: prefs.dietary_preferences || "",
      accessibility_needs: prefs.accessibility_needs || "",
      interestsText: (prefs.interests || []).join(", "),
    });
  }, [profileData]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSavedBanner(false);
    const ok = await onSave({
      full_name: form.full_name.trim(),
      home_city: form.home_city.trim(),
      preferred_currency: form.preferred_currency.trim() || "INR",
      preferences: {
        preferred_travel_style: form.preferred_travel_style,
        preferred_accommodation: form.preferred_accommodation,
        preferred_transport: form.preferred_transport,
        dietary_preferences: form.dietary_preferences.trim(),
        accessibility_needs: form.accessibility_needs.trim(),
        interests: form.interestsText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      },
    });
    if (ok) setSavedBanner(true);
  };

  return (
    <form onSubmit={handleSubmit} className="card-surface space-y-6 p-6">
      <div className="flex items-center gap-3 border-b border-slate-100 pb-4">
        <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-navy-800 text-white">
          <UserCircle className="h-7 w-7 text-tealbrand-100" />
        </span>
        <div>
          <h2 className="text-lg font-bold text-navy-900">{user.full_name}</h2>
          <p className="text-xs text-slate-500">{user.email}</p>
        </div>
      </div>

      {savedBanner && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs font-semibold text-emerald-800">
          <CheckCircle2 className="h-4 w-4" />
          Profile and default travel preferences updated in SQLite3.
        </div>
      )}

      {error && <ErrorMessage title="Update failed" message={error} />}

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">Full Name</label>
          <input
            type="text"
            value={form.full_name}
            onChange={(e) => setForm((f) => ({ ...f, full_name: e.target.value }))}
            className="input-field"
            required
          />
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">Home City</label>
          <input
            type="text"
            value={form.home_city}
            onChange={(e) => setForm((f) => ({ ...f, home_city: e.target.value }))}
            placeholder="e.g. Bengaluru"
            className="input-field"
          />
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Preferred Currency
          </label>
          <select
            value={form.preferred_currency}
            onChange={(e) => setForm((f) => ({ ...f, preferred_currency: e.target.value }))}
            className="input-field"
          >
            <option value="INR">INR (Indian Rupee)</option>
            <option value="USD">USD</option>
            <option value="EUR">EUR</option>
          </select>
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Travel Style
          </label>
          <select
            value={form.preferred_travel_style}
            onChange={(e) => setForm((f) => ({ ...f, preferred_travel_style: e.target.value }))}
            className="input-field"
          >
            <option value="balanced">Balanced</option>
            <option value="relaxed">Relaxed</option>
            <option value="adventure">Adventure</option>
            <option value="luxury">Luxury</option>
            <option value="budget">Budget Backpacking</option>
          </select>
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Default Accommodation
          </label>
          <select
            value={form.preferred_accommodation}
            onChange={(e) => setForm((f) => ({ ...f, preferred_accommodation: e.target.value }))}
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
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Preferred Transport
          </label>
          <select
            value={form.preferred_transport}
            onChange={(e) => setForm((f) => ({ ...f, preferred_transport: e.target.value }))}
            className="input-field"
          >
            <option value="train">Train</option>
            <option value="flight">Flight</option>
            <option value="bus">Bus</option>
            <option value="car">Car</option>
          </select>
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Dietary Preferences
          </label>
          <input
            type="text"
            value={form.dietary_preferences}
            onChange={(e) => setForm((f) => ({ ...f, dietary_preferences: e.target.value }))}
            placeholder="e.g. Vegetarian"
            className="input-field"
          />
        </div>
        <div>
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Accessibility Needs
          </label>
          <input
            type="text"
            value={form.accessibility_needs}
            onChange={(e) => setForm((f) => ({ ...f, accessibility_needs: e.target.value }))}
            placeholder="Optional accessibility requirements"
            className="input-field"
          />
        </div>
        <div className="sm:col-span-2">
          <label className="mb-1.5 block text-sm font-medium text-slate-700">
            Interests (comma-separated)
          </label>
          <input
            type="text"
            value={form.interestsText}
            onChange={(e) => setForm((f) => ({ ...f, interestsText: e.target.value }))}
            placeholder="Heritage, Food, Photography, Wildlife"
            className="input-field"
          />
        </div>
      </div>

      <button type="submit" disabled={saving} className="btn-primary">
        <Save className="h-4 w-4" />
        {saving ? "Saving Profile..." : "Save Profile"}
      </button>
    </form>
  );
}
