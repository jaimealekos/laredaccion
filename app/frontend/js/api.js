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

const URL_KEY = /(^|_)(url|image|logo)$/;

/**
 * Anula las direcciones que no sean web (`javascript:`, `data:`…) en una
 * respuesta. El backend ya las filtra; esto evita que un fallo suyo acabe en un
 * enlace. Se miran como el navegador, que ignora espacios y saltos.
 */
export function dropUnsafeUrls(value) {
  if (!value || typeof value !== "object") return value;
  for (const [key, item] of Object.entries(value)) {
    if (typeof item !== "string") {
      dropUnsafeUrls(item);
    } else if (URL_KEY.test(key)) {
      const scheme = item.replace(/[\u0000-\u0020]/g, "").match(/^([a-z][a-z0-9+.-]*):/i)?.[1];
      if (scheme && !/^https?$/i.test(scheme)) value[key] = null;
    }
  }
  return value;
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
    return dropUnsafeUrls(data);
  }

  /**
   * Lo que se lee en la web se pide sin la cookie: con la sesión abierta sale
   * exactamente lo mismo que ve un visitante, copias de nginx incluidas.
   */
  function publicRequest(path) {
    return request(path, { credentials: "omit" });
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

    photoPriority: () => request("/photo-priority"),

    savePhotoPriority: (items) =>
      request("/photo-priority", methodJson("PUT", { items })),

    saveProxy: (body) => request("/proxy", methodJson("PUT", body)),

    deleteProxy: () => request("/proxy", { method: "DELETE" }),

    testProxy: (url) =>
      request("/proxy/test", json(url ? { url } : {})),

    digests: () => publicRequest("/digests"),

    digestForDay: (day) => publicRequest(`/digests/${encodeURIComponent(day)}`),

    views: () => publicRequest("/views"),

    stories: (viewKey, { limit, offset } = {}) => {
      const params = new URLSearchParams();
      params.set("view", viewKey);
      if (limit !== undefined && limit !== null) params.set("limit", String(limit));
      if (offset !== undefined && offset !== null) params.set("offset", String(offset));
      return publicRequest(`/stories?${params.toString()}`);
    },

    story: (id) => publicRequest(`/stories/${encodeURIComponent(id)}`),

    opinion: () => publicRequest("/opinion"),

    outlook: () => publicRequest("/mirada"),

    ideologyProposal: () => request("/ideology-proposal"),

    applyIdeologyProposal: () => request("/ideology-proposal", json({})),

    criteria: () => request("/criteria"),

    voteCriteria: ({ a, b, choice }) => request("/criteria/votes", json({ a, b, choice })),

    saveCriteriaWeight: (weight) =>
      request("/criteria/weight", methodJson("PUT", { weight })),

    editorial: ({ limit, offset } = {}) => {
      const params = new URLSearchParams();
      if (limit !== undefined && limit !== null) params.set("limit", String(limit));
      if (offset !== undefined && offset !== null) params.set("offset", String(offset));
      const query = params.toString();
      return publicRequest(query ? `/editorial?${query}` : "/editorial");
    },

    videos: () => publicRequest("/videos"),

    videoCompetition: (id) =>
      publicRequest(`/videos/${encodeURIComponent(id)}`),

    opinionTopics: () => request("/opinion-topics"),

    saveOpinionTopic: (id, hidden) =>
      request(
        `/opinion-topics/${encodeURIComponent(id)}`,
        methodJson("PUT", { hidden: Boolean(hidden) }),
      ),

    saveOpinionStance: (topicId, articleId, stance, question) =>
      request(
        `/opinion-topics/${encodeURIComponent(topicId)}/columns/${encodeURIComponent(articleId)}`,
        methodJson("PUT", { stance, question }),
      ),

    search: (q) =>
      publicRequest(`/search?${new URLSearchParams({ q: q ?? "" }).toString()}`),

    digest: () => publicRequest("/digest/latest"),

    archive: () => publicRequest("/archive"),

    archiveSnapshot: (id) => publicRequest(`/archive/${encodeURIComponent(id)}`),

    weekly: () => publicRequest("/weekly"),

    weeklyLatest: () => publicRequest("/weekly/latest"),

    weeklyForDay: (day) => publicRequest(`/weekly/${encodeURIComponent(day)}`),

    status: () => request("/status"),

    monitor: () => request("/monitor"),

    /** Con sesión de administrador trae además los apagados y la descarga. */
    sources: () => request("/sources"),

    publicSources: () => publicRequest("/sources"),

    discoverSource: (url) => request("/sources/discover", json({ url })),

    addSource: (source) => request("/sources", json(source)),

    deleteSource: (id) =>
      request(`/sources/${encodeURIComponent(id)}`, { method: "DELETE" }),

    sourceFront: (id, at) => {
      const params = new URLSearchParams();
      if (at !== undefined && at !== null) params.set("at", at);
      const query = params.toString();
      return publicRequest(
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

    cycle: () => request("/cycle", json({})),
  };
}
