/**
 * Centralized Fetch API client for communicating with the Python HTTP backend.
 * Uses session cookies (`credentials: "include"`) and never persists tokens in localStorage.
 */

function normalizeApiBaseUrl(rawValue) {
  let cleaned = String(rawValue ?? "")
    .trim()
    .replace(/^['"]+|['"]+$/g, "")
    .trim();
  if (!cleaned) return "";

  if (!/^https?:\/\//i.test(cleaned) && !cleaned.startsWith("/")) {
    const scheme = /^(localhost|127\.0\.0\.1)(:\d+)?(\/|$)/i.test(cleaned)
      ? "http://"
      : "https://";
    cleaned = `${scheme}${cleaned}`;
  }

  return cleaned.replace(/\/+$/, "").replace(/\/api$/i, "");
}

export const API_BASE_URL = normalizeApiBaseUrl(import.meta.env.VITE_API_BASE_URL);

export class ApiError extends Error {
  constructor(message, status = 0, fieldErrors = {}, data = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fieldErrors = fieldErrors || {};
    this.data = data;
  }
}

export async function apiRequest(path, options = {}) {
  const {
    method = "GET",
    body,
    headers = {},
    timeoutMs = 60000,
    signal: externalSignal,
    suppressAuthEvent = false,
  } = options;

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", () => controller.abort(), { once: true });
    }
  }

  const fetchOptions = {
    method,
    credentials: "include",
    headers: {
      Accept: "application/json",
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...headers,
    },
    signal: controller.signal,
  };

  if (body !== undefined) {
    fetchOptions.body = JSON.stringify(body);
  }

  const url = `${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`;

  let response;
  try {
    response = await fetch(url, fetchOptions);
  } catch (err) {
    clearTimeout(timeoutId);
    if (err.name === "AbortError") {
      throw new ApiError("Request timed out or was cancelled.", 408);
    }
    throw new ApiError(
      "Unable to reach the Python backend server. Ensure the backend is running.",
      0
    );
  } finally {
    clearTimeout(timeoutId);
  }

  let parsed = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
  }

  if (!response.ok) {
    const fallbackMessage =
      response.status === 405
        ? "Request failed with status 405. The request hit a static frontend server instead of the Python backend. Set VITE_API_BASE_URL to your backend URL (e.g. https://<your-backend>.onrender.com) and redeploy, or run via the Vite proxy."
        : `Request failed with status ${response.status}.`;
    const message =
      (parsed && (parsed.error || parsed.message)) || fallbackMessage;
    const fieldErrors = (parsed && parsed.field_errors) || {};

    if (response.status === 401 && !suppressAuthEvent) {
      window.dispatchEvent(new CustomEvent("auth:expired", { detail: { message } }));
    }
    throw new ApiError(message, response.status, fieldErrors, parsed);
  }

  return parsed || { success: true };
}
