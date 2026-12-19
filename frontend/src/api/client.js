export const API_ORIGIN = import.meta.env.VITE_API_ORIGIN || (import.meta.env.DEV ? "http://127.0.0.1:8000" : window.location.origin);
const API_BASE = `${API_ORIGIN}/api`;
const USER_ID_STORAGE_KEY = "facadegpt.localUserId";
const USER_ID_COOKIE_KEY = "facadegpt_user_id";
const USER_ID_MAX_AGE_SECONDS = 60 * 60 * 24 * 365;
let cachedUserId = "";

function createLocalUserId() {
  if (globalThis.crypto?.randomUUID) return `local:${globalThis.crypto.randomUUID()}`;
  const random = Math.random().toString(36).slice(2);
  return `local:${Date.now().toString(36)}-${random}`;
}

function readUserIdCookie() {
  try {
    const prefix = `${USER_ID_COOKIE_KEY}=`;
    const item = document.cookie.split(";").map((part) => part.trim()).find((part) => part.startsWith(prefix));
    return item ? decodeURIComponent(item.slice(prefix.length)) : "";
  } catch {
    return "";
  }
}

function persistUserId(userId) {
  try {
    window.localStorage.setItem(USER_ID_STORAGE_KEY, userId);
  } catch {
    // Some embedded or privacy-focused browsers disable localStorage.
  }
  try {
    document.cookie = `${USER_ID_COOKIE_KEY}=${encodeURIComponent(userId)}; Max-Age=${USER_ID_MAX_AGE_SECONDS}; Path=/; SameSite=Lax`;
  } catch {
    // The server also writes the same first-party cookie as a fallback.
  }
}

export function getFacadeGPTUserId() {
  if (cachedUserId) return cachedUserId;
  try {
    const stored = window.localStorage.getItem(USER_ID_STORAGE_KEY);
    if (stored) {
      cachedUserId = stored;
      persistUserId(cachedUserId);
      return cachedUserId;
    }
  } catch {
    // Fall through to the cookie backup.
  }
  cachedUserId = readUserIdCookie() || createLocalUserId();
  persistUserId(cachedUserId);
  return cachedUserId;
}

export function assetUrl(url) {
  if (!url) return "";
  if (url.startsWith("http")) return url;
  return `${API_ORIGIN}${url}`;
}

async function request(path, options = {}) {
  const { headers, ...fetchOptions } = options;
  const res = await fetch(`${API_BASE}${path}`, {
    ...fetchOptions,
    headers: {
      "Content-Type": "application/json",
      "X-FacadeGPT-User-Id": getFacadeGPTUserId(),
      ...(headers || {}),
    },
  });
  if (!res.ok) {
    const text = await res.text();
    try {
      const payload = JSON.parse(text);
      throw new Error(payload.detail || text || `HTTP ${res.status}`);
    } catch (error) {
      if (error instanceof SyntaxError) throw new Error(text || `HTTP ${res.status}`);
      throw error;
    }
  }
  if (res.status === 204) return null;
  const contentType = res.headers.get("content-type") || "";
  if (!contentType.includes("application/json")) {
    const text = await res.text();
    throw new Error(`Expected JSON from API but received ${contentType || "an unknown content type"}: ${text.slice(0, 120)}`);
  }
  return res.json();
}

export const api = {
  listProjects: () => request("/projects"),
  createProject: (name) => request("/projects", { method: "POST", body: JSON.stringify({ name }) }),
  deleteProject: (id) => request(`/projects/${id}`, { method: "DELETE" }),
  getProject: (id) => request(`/projects/${id}`),
  getProjectMessages: (id) => request(`/projects/${id}/messages`),
  chatProject: (id, message) => request(`/agent/projects/${id}/chat`, { method: "POST", body: JSON.stringify({ message }) }),
  getProjectSchemes: (id) => request(`/projects/${id}/schemes`),
  parseDemand: (id, natural_language) => request(`/projects/${id}/parse-demand`, { method: "POST", body: JSON.stringify({ natural_language }) }),
  updateWeights: (id, weights) => request(`/projects/${id}/weights`, { method: "PUT", body: JSON.stringify(weights) }),
  updateOrientation: (id, orientation) => request(`/projects/${id}/orientation`, { method: "PUT", body: JSON.stringify({ orientation }) }),
  generateSchemes: (id, payload) => request(`/projects/${id}/generate-schemes`, { method: "POST", body: JSON.stringify(payload) }),
  getProjectImages: (id) => request(`/projects/${id}/images`),
  createProjectImage: (id, payload) => request(`/projects/${id}/images`, { method: "POST", body: JSON.stringify(payload) }),
  deleteProjectImage: (projectId, imageId) => request(`/projects/${projectId}/images/${imageId}`, { method: "DELETE" }),
  getProjectRenders: (id) => request(`/projects/${id}/renders`),
  getScheme: (id) => request(`/schemes/${id}`),
  deleteScheme: (id) => request(`/schemes/${id}`, { method: "DELETE" }),
  getFeedback: (id) => request(`/schemes/${id}/teaching-feedback`),
  getSchemeRenders: (id) => request(`/schemes/${id}/renders`),
  getViews: () => request("/render/view-options"),
  getRenderStyles: () => request("/render/style-options"),
  renderScheme: (id, payload) => request(`/schemes/${id}/render`, { method: "POST", body: JSON.stringify(payload) }),
  getLab: () => request("/lab"),
  evaluateLab: (params, orientation = "南") => request("/lab/evaluate", { method: "POST", body: JSON.stringify({ params, orientation }) }),
  getKnowledgeStatus: () => request("/knowledge/status"),
  rebuildKnowledge: () => request("/knowledge/rebuild", { method: "POST", body: JSON.stringify({ use_api_embeddings: true }) }),
};
