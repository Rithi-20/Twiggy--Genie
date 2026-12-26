const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

export function getApiBase() {
  return API_BASE;
}

async function apiRequest(path, { method = "GET", token = null, body = null, timeoutMs = 20000 } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let resp;
  try {
    resp = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body !== null ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
  } catch (err) {
    if (err.name === "AbortError") {
      throw new Error("Request timed out. Check that the backend server and database are reachable.");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }

  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const errMsg = data?.error?.message || data?.detail || `Request failed (${resp.status})`;
    const err = new Error(errMsg);
    err.status = resp.status;
    err.code = data?.error?.code;
    throw err;
  }
  return data;
}

export const api = {
  signup: (payload) => apiRequest("/api/auth/signup", { method: "POST", body: payload }),
  login: (payload) => apiRequest("/api/auth/login", { method: "POST", body: payload }),
  createEvalToken: (payload) => apiRequest("/api/eval/token", { method: "POST", body: payload }),
  getMe: (token) => apiRequest("/api/auth/me", { token }),
  getCart: (token) => apiRequest("/api/cart", { token }),
  listOrders: (token) => apiRequest("/api/orders", { token }),
  trackOrder: (token, orderId) => apiRequest(`/api/orders/${orderId}`, { token }),
  getGenieStatus: () => apiRequest("/api/genie/status"),
};

