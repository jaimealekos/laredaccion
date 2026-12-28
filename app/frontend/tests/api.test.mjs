import test from "node:test";
import assert from "node:assert/strict";

import { ApiError, createApi, dropUnsafeUrls } from "../js/api.js";

function jsonResponse(status, body) {
  return {
    status,
    ok: status >= 200 && status < 300,
    async json() {
      return body;
    },
  };
}

test("stories compone la URL con vista, límite y desplazamiento", async () => {
  const calls = [];
  const fetchImpl = async (url) => {
    calls.push(url);
    return jsonResponse(200, { items: [], view: null });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.stories("general", { limit: 10, offset: 20 });

  assert.deepEqual(calls, ["/api/v1/stories?view=general&limit=10&offset=20"]);
});

test("lo que se lee va sin cookie y lo de administración, con ella", async () => {
  const calls = [];
  const api = createApi("/api/v1", async (url, options = {}) => {
    calls.push([url, options.credentials ?? null]);
    return jsonResponse(200, { items: [] });
  });
  await api.stories("general", { limit: 40, offset: 0 });
  await api.story(5);
  await api.search("x");
  await api.publicSources();
  await api.sources();
  await api.session();
  await api.settings();
  assert.deepEqual(calls.map((call) => call[1]), ["omit", "omit", "omit", "omit", null, null, null]);
});

test("un 404 lanza ApiError con el mensaje del cuerpo", async () => {
  const fetchImpl = async () =>
    jsonResponse(404, { error: "La vista «general» no existe." });

  const api = createApi("/api/v1", fetchImpl);

  await assert.rejects(
    () => api.stories("general"),
    (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.name, "ApiError");
      assert.equal(error.status, 404);
      assert.equal(error.message, "La vista «general» no existe.");
      return true;
    },
  );
});

test("un 2xx con cuerpo no JSON lanza ApiError de respuesta no válida", async () => {
  const fetchImpl = async () => ({
    status: 200,
    ok: true,
    async json() {
      throw new SyntaxError("Unexpected token < in JSON");
    },
  });

  const api = createApi("/api/v1", fetchImpl);

  await assert.rejects(
    () => api.views(),
    (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 200);
      assert.equal(error.message, "Respuesta no válida del servidor");
      return true;
    },
  );
});

test("search codifica el texto", async () => {
  const calls = [];
  const fetchImpl = async (url) => {
    calls.push(url);
    return jsonResponse(200, { items: [] });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.search("China y España");

  assert.deepEqual(calls, ["/api/v1/search?q=China+y+Espa%C3%B1a"]);
});

test("ya no expone interés, vistas propias ni eventos de lectura", () => {
  const api = createApi("/api/v1", async () => jsonResponse(200, {}));
  for (const name of ["interest", "createView", "deleteView", "sendEvents", "beaconEvents"]) {
    assert.equal(api[name], undefined, name);
  }
  assert.equal(typeof api.views, "function");
});

test("monitor pide el informe del monitor", async () => {
  const calls = [];
  const fetchImpl = async (url) => {
    calls.push(url);
    return jsonResponse(200, { overall: {}, lights: [] });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.monitor();

  assert.deepEqual(calls, ["/api/v1/monitor"]);
});

test("opinion pide la sección de opinión", async () => {
  const calls = [];
  const fetchImpl = async (url) => {
    calls.push(url);
    return jsonResponse(200, { items: [] });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.opinion();

  assert.deepEqual(calls, ["/api/v1/opinion"]);
});

test("editorial pide la sección con limit y offset", async () => {
  const calls = [];
  const fetchImpl = async (url) => {
    calls.push(url);
    return jsonResponse(200, { items: [], total: 0 });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.editorial({ limit: 100, offset: 100 });
  await api.editorial();

  assert.deepEqual(calls, [
    "/api/v1/editorial?limit=100&offset=100",
    "/api/v1/editorial",
  ]);
});

test("los temas de opinión usan sus rutas y métodos", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push([url, options.method ?? "GET", options.body ?? null]);
    return jsonResponse(200, { items: [] });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.opinionTopics();
  await api.saveOpinionTopic(7, true);
  await api.saveOpinionTopic("tema con espacio", false);
  await api.saveOpinionStance(7, "a/b", "yes", "¿Sí?");

  assert.deepEqual(
    calls.map(([url, method]) => `${method} ${url}`),
    [
      "GET /api/v1/opinion-topics",
      "PUT /api/v1/opinion-topics/7",
      "PUT /api/v1/opinion-topics/tema%20con%20espacio",
      "PUT /api/v1/opinion-topics/7/columns/a%2Fb",
    ],
  );
  assert.deepEqual(JSON.parse(calls[1][2]), { hidden: true });
  assert.deepEqual(JSON.parse(calls[2][2]), { hidden: false });
  assert.deepEqual(JSON.parse(calls[3][2]), { stance: "yes", question: "¿Sí?" });
});

test("sesión, autenticación, cuentas y resúmenes usan sus rutas", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push([url, options.method ?? "GET", options.body ?? null]);
    if (url.endsWith("/auth/logout") || url.endsWith("/auth/password")) {
      return { status: 204, ok: true };
    }
    return jsonResponse(200, { items: [] });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.session();
  await api.login("ana@example.com", "secreta-larga");
  await api.logout();
  await api.changePassword("vieja", "nueva-larga");
  await api.inviteInfo("tok en uno");
  await api.acceptInvite("tok", "nueva-larga");
  await api.users();
  await api.createUser("ana", "ana@example.com");
  await api.inviteUser(3);
  await api.digests();
  await api.digestForDay("2026-12-03");

  assert.deepEqual(
    calls.map(([url, method]) => `${method} ${url}`),
    [
      "GET /api/v1/session",
      "POST /api/v1/auth/login",
      "POST /api/v1/auth/logout",
      "POST /api/v1/auth/password",
      "POST /api/v1/auth/invite/check",
      "POST /api/v1/auth/invite",
      "GET /api/v1/users",
      "POST /api/v1/users",
      "POST /api/v1/users/3/invite",
      "GET /api/v1/digests",
      "GET /api/v1/digests/2026-12-03",
    ],
  );
  assert.deepEqual(JSON.parse(calls[1][2]), {
    login: "ana@example.com",
    password: "secreta-larga",
  });
  assert.deepEqual(JSON.parse(calls[3][2]), { current: "vieja", new: "nueva-larga" });
  assert.deepEqual(JSON.parse(calls[4][2]), { token: "tok en uno" });
  assert.deepEqual(JSON.parse(calls[7][2]), {
    username: "ana",
    email: "ana@example.com",
  });
  assert.equal(api.makeDigest, undefined);
});

test("las operaciones de correo usan /mail y sus métodos", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push([url, options.method ?? "GET", options.body ?? null]);
    if (options.method === "DELETE") return { status: 204, ok: true };
    return jsonResponse(200, { configured: false });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.mail();
  await api.saveMail("ana@gmail.com", "abcd efgh ijkl mnop");
  await api.testMail();
  const deleted = await api.deleteMail();

  assert.deepEqual(
    calls.map(([url, method]) => `${method} ${url}`),
    [
      "GET /api/v1/mail",
      "PUT /api/v1/mail",
      "POST /api/v1/mail/test",
      "DELETE /api/v1/mail",
    ],
  );
  assert.deepEqual(JSON.parse(calls[1][2]), {
    address: "ana@gmail.com",
    app_password: "abcd efgh ijkl mnop",
  });
  assert.equal(deleted, null);
});

test("las rutas del proxy usan /proxy y sus métodos", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push([url, options.method ?? "GET", options.body ?? null]);
    if (options.method === "DELETE") return { status: 204, ok: true };
    return jsonResponse(200, { url: null, enabled: false });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.proxy();
  await api.saveProxy({
    url: "https://proxy.example:8080",
    username: "ana",
    password: "secreta",
    enabled: true,
  });
  await api.testProxy();
  await api.testProxy("https://ejemplo.com");
  const removed = await api.deleteProxy();

  assert.deepEqual(
    calls.map(([url, method]) => `${method} ${url}`),
    [
      "GET /api/v1/proxy",
      "PUT /api/v1/proxy",
      "POST /api/v1/proxy/test",
      "POST /api/v1/proxy/test",
      "DELETE /api/v1/proxy",
    ],
  );
  assert.deepEqual(JSON.parse(calls[1][2]), {
    url: "https://proxy.example:8080",
    username: "ana",
    password: "secreta",
    enabled: true,
  });
  assert.deepEqual(JSON.parse(calls[2][2]), {});
  assert.deepEqual(JSON.parse(calls[3][2]), { url: "https://ejemplo.com" });
  assert.equal(removed, null);
});

test("descubrir, añadir y quitar fuentes usan las rutas nuevas", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push([url, options.method ?? "GET", options.body ?? null]);
    if (options.method === "DELETE") return { status: 204, ok: true };
    return jsonResponse(201, { id: "elsaltodiario" });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.discoverSource("elsaltodiario.com");
  await api.addSource({
    id: "elsaltodiario",
    name: "El Salto",
    category: "general",
    home_url: "https://elsaltodiario.com",
    rss_urls: ["https://elsaltodiario.com/feed"],
    scrape_home: true,
  });
  const removed = await api.deleteSource("el país");

  assert.deepEqual(
    calls.map(([url, method]) => `${method} ${url}`),
    [
      "POST /api/v1/sources/discover",
      "POST /api/v1/sources",
      "DELETE /api/v1/sources/el%20pa%C3%ADs",
    ],
  );
  assert.deepEqual(JSON.parse(calls[0][2]), { url: "elsaltodiario.com" });
  assert.deepEqual(JSON.parse(calls[1][2]), {
    id: "elsaltodiario",
    name: "El Salto",
    category: "general",
    home_url: "https://elsaltodiario.com",
    rss_urls: ["https://elsaltodiario.com/feed"],
    scrape_home: true,
  });
  assert.equal(removed, null);
});

test("las exclusiones y el orden del usuario usan GET y PUT /me/sources", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push([url, options.method ?? "GET", options.body ?? null]);
    return jsonResponse(200, {
      excluded: ["marca"],
      order: { general: ["as"], deportes: [] },
    });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.mySources();
  await api.saveMySources(["marca", "as"], {
    general: ["as"],
    deportes: ["marca"],
  });

  assert.deepEqual(
    calls.map(([url, method]) => `${method} ${url}`),
    ["GET /api/v1/me/sources", "PUT /api/v1/me/sources"],
  );
  assert.deepEqual(JSON.parse(calls[1][2]), {
    excluded: ["marca", "as"],
    order: { general: ["as"], deportes: ["marca"] },
  });
});

test("la configuración del motor de IA usa sus rutas y métodos", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push([url, options.method ?? "GET", options.body ?? null]);
    if (options.method === "DELETE") return { status: 204, ok: true };
    return jsonResponse(200, { items: [] });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.aiConfig();
  await api.saveAIConfig({
    chat_provider: "deepseek",
    chat_model: "deepseek-v4.1-flash",
    embed_provider: "openrouter",
    monthly_budget_usd: 20,
  });
  await api.saveAIKey("open code", "sk-secreta");
  const removed = await api.deleteAIKey("openrouter");
  await api.aiModels("open code");

  assert.deepEqual(
    calls.map(([url, method]) => `${method} ${url}`),
    [
      "GET /api/v1/ai/config",
      "PUT /api/v1/ai/config",
      "PUT /api/v1/ai/keys/open%20code",
      "DELETE /api/v1/ai/keys/openrouter",
      "GET /api/v1/ai/providers/open%20code/models",
    ],
  );
  assert.deepEqual(JSON.parse(calls[1][2]), {
    chat_provider: "deepseek",
    chat_model: "deepseek-v4.1-flash",
    embed_provider: "openrouter",
    monthly_budget_usd: 20,
  });
  assert.deepEqual(JSON.parse(calls[2][2]), { api_key: "sk-secreta" });
  assert.equal(removed, null);
});

test("archive, archiveSnapshot y sourceFront con at componen sus URLs", async () => {
  const calls = [];
  const fetchImpl = async (url) => {
    calls.push(url);
    return jsonResponse(200, { items: [] });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.archive();
  await api.archiveSnapshot(7);
  await api.sourceFront("elpais", "2026-12-01T08:00:00+01:00");

  assert.deepEqual(calls, [
    "/api/v1/archive",
    "/api/v1/archive/7",
    "/api/v1/sources/elpais/front?at=2026-12-01T08%3A00%3A00%2B01%3A00",
  ]);
});

test("las solicitudes y accesos de la API usan sus rutas y métodos", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push([url, options.method ?? "GET", options.body ?? null]);
    return jsonResponse(200, { items: [], key: "clave", emailed: false });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.requestApiAccess("Ana", "ana@example.com", "Quiero el RSS");
  await api.apiClients();
  await api.approveApiClient(4);
  await api.rejectApiClient(5);
  await api.revokeApiClient(4);

  assert.deepEqual(
    calls.map(([url, method]) => `${method} ${url}`),
    [
      "POST /api/v1/api-requests",
      "GET /api/v1/api-clients",
      "POST /api/v1/api-clients/4/approve",
      "POST /api/v1/api-clients/5/reject",
      "POST /api/v1/api-clients/4/revoke",
    ],
  );
  assert.deepEqual(JSON.parse(calls[0][2]), {
    name: "Ana",
    email: "ana@example.com",
    purpose: "Quiero el RSS",
  });
});

test("vídeos: lista de competiciones y detalle por id", async () => {
  const calls = [];
  const fetchImpl = async (url) => {
    calls.push(url);
    return jsonResponse(200, { competitions: [] });
  };

  const api = createApi("/api/v1", fetchImpl);
  await api.videos();
  await api.videoCompetition("la liga");

  assert.deepEqual(calls, [
    "/api/v1/videos",
    "/api/v1/videos/la%20liga",
  ]);
});

test("las direcciones que no son web llegan anuladas, también las disfrazadas", async () => {
  const body = {
    items: [
      { title: "javascript: qué es", url: "javascript:alert(1)", image: "https://a.es/f.jpg" },
      { url: " JaVa\nscript:alert(1)", home_logo: "data:text/html,x", photos: [{ url: "vbscript:x" }] },
      { url: "https://a.es/x?u=javascript:1", image: "/fotos/a.jpg", full_image: null },
    ],
  };
  const api = createApi("/api/v1", async () => jsonResponse(200, body));

  assert.deepEqual((await api.stories("general")).items, [
    { title: "javascript: qué es", url: null, image: "https://a.es/f.jpg" },
    { url: null, home_logo: null, photos: [{ url: null }] },
    { url: "https://a.es/x?u=javascript:1", image: "/fotos/a.jpg", full_image: null },
  ]);
  assert.equal(dropUnsafeUrls(null), null);
});
