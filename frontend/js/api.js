/**
 * Cliente de la API de La Redacción.
 * Es la única pieza del frontend que conoce las URLs del backend.
 */

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function createApi(baseUrl = "/api/v1", fetchImpl = fetch) {
  const root = baseUrl.replace(/\/+$/, "");

  async function request(path, options = {}) {
    const response = await fetchImpl(root + path, options);
    const ok = response.ok ?? (response.status >= 200 && response.status < 300);
    let data = null;
    if (response.status !== 204) {
      try {
        data = await response.json();
      } catch {
        if (ok) {
          throw new ApiError(response.status, "Respuesta no válida del servidor");
        }
        data = null;
      }
    }
    if (!ok) {
      const message = (data && data.error) || `Error ${response.status}`;
      throw new ApiError(response.status, message);
    }
    return data;
  }

  function methodJson(method, body) {
    return {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    };
  }

  function json(body) {
    return methodJson("POST", body);
  }

  function patchJson(body) {
    return methodJson("PATCH", body);
  }

  return {
    session: () => request("/session"),

    login: (login, password) => request("/auth/login", json({ login, password })),

    logout: () => request("/auth/logout", { method: "POST" }),

    changePassword: (current, password) =>
      request("/auth/password", json({ current, new: password })),

    inviteInfo: (token) =>
      request("/auth/invite/check", json({ token })),

    acceptInvite: (token, password) =>
      request("/auth/invite", json({ token, password })),

    users: () => request("/users"),

    createUser: (username, email) => request("/users", json({ username, email })),

    inviteUser: (id) =>
      request(`/users/${encodeURIComponent(id)}/invite`, json({})),

    requestApiAccess: (name, email, purpose) =>
      request("/api-requests", json({ name, email, purpose })),

    apiClients: () => request("/api-clients"),

    approveApiClient: (id) =>
      request(`/api-clients/${encodeURIComponent(id)}/approve`, json({})),

    rejectApiClient: (id) =>
      request(`/api-clients/${encodeURIComponent(id)}/reject`, json({})),

    revokeApiClient: (id) =>
      request(`/api-clients/${encodeURIComponent(id)}/revoke`, json({})),

    xBot: () => request("/x"),

    saveXBot: (body) => request("/x", methodJson("PUT", body)),

    deleteXBot: () => request("/x", { method: "DELETE" }),

    discardXQueue: (id) =>
      request(`/x/queue/${encodeURIComponent(id)}`, { method: "DELETE" }),

    mail: () => request("/mail"),

    saveMail: (address, app_password) =>
      request("/mail", methodJson("PUT", { address, app_password })),

    deleteMail: () => request("/mail", { method: "DELETE" }),

    testMail: () => request("/mail/test", json({})),

    proxy: () => request("/proxy"),

    saveProxy: (body) => request("/proxy", methodJson("PUT", body)),

    deleteProxy: () => request("/proxy", { method: "DELETE" }),

    testProxy: (url) =>
      request("/proxy/test", json(url ? { url } : {})),

    digests: () => request("/digests"),

    digestForDay: (day) => request(`/digests/${encodeURIComponent(day)}`),

    views: () => request("/views"),

    stories: (viewKey, { limit, offset } = {}) => {
      const params = new URLSearchParams();
      params.set("view", viewKey);
      if (limit !== undefined && limit !== null) params.set("limit", String(limit));
      if (offset !== undefined && offset !== null) params.set("offset", String(offset));
      return request(`/stories?${params.toString()}`);
    },

    story: (id) => request(`/stories/${encodeURIComponent(id)}`),

    opinion: () => request("/opinion"),

    search: (q) =>
      request(`/search?${new URLSearchParams({ q: q ?? "" }).toString()}`),

    digest: () => request("/digest/latest"),

    archive: () => request("/archive"),

    archiveSnapshot: (id) => request(`/archive/${encodeURIComponent(id)}`),

    weekly: () => request("/weekly"),

    weeklyLatest: () => request("/weekly/latest"),

    weeklyForDay: (day) => request(`/weekly/${encodeURIComponent(day)}`),

    ranking: (period = "week", offset = 0) => {
      const params = new URLSearchParams({
        period: period === "month" ? "month" : "week",
        offset: String(offset),
      });
      return request(`/ranking?${params.toString()}`);
    },

    interest: () => request("/interest"),

    status: () => request("/status"),

    monitor: () => request("/monitor"),

    sources: () => request("/sources"),

    discoverSource: (url) => request("/sources/discover", json({ url })),

    addSource: (source) => request("/sources", json(source)),

    deleteSource: (id) =>
      request(`/sources/${encodeURIComponent(id)}`, { method: "DELETE" }),

    sourceFront: (id, at) => {
      const params = new URLSearchParams();
      if (at !== undefined && at !== null) params.set("at", at);
      const query = params.toString();
      return request(
        `/sources/${encodeURIComponent(id)}/front${query ? `?${query}` : ""}`,
      );
    },

    patchSource: (id, body) =>
      request(`/sources/${encodeURIComponent(id)}`, patchJson(body)),

    mySources: () => request("/me/sources"),

    saveMySources: (excluded, order) =>
      request("/me/sources", methodJson("PUT", { excluded, order })),

    usage: () => request("/ai/usage"),

    account: () => request("/ai/account"),

    aiConfig: () => request("/ai/config"),

    saveAIConfig: (body) => request("/ai/config", methodJson("PUT", body)),

    saveAIKey: (provider, key) =>
      request(
        `/ai/keys/${encodeURIComponent(provider)}`,
        methodJson("PUT", { api_key: key }),
      ),

    deleteAIKey: (provider) =>
      request(`/ai/keys/${encodeURIComponent(provider)}`, { method: "DELETE" }),

    aiModels: (provider) =>
      request(`/ai/providers/${encodeURIComponent(provider)}/models`),

    settings: () => request("/settings"),

    patchSettings: (body) => request("/settings", patchJson(body)),

    createView: (name, description) => request("/views", json({ name, description })),

    deleteView: (key) => request(`/views/${encodeURIComponent(key)}`, { method: "DELETE" }),

    cycle: () => request("/cycle", json({})),

    sendEvents: (events) => request("/events", json({ events })),

    beaconEvents: (events) =>
      navigator.sendBeacon(
        `${root}/events`,
        new Blob([JSON.stringify({ events })], { type: "application/json" }),
      ),
  };
}
