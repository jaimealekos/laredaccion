import test from "node:test";
import assert from "node:assert/strict";

import {
  adminPage,
  adminRedirect,
  discoveryCard,
  loadMailAdmin,
  loadSourcesAdmin,
  mailState,
  sourceFromDiscovery,
  sourceUrlInput,
} from "../js/admin.js";

test("adminPage reconoce las secciones y cae en Recogida y archivo", () => {
  assert.equal(adminPage(["admin"]), "recogida");
  assert.equal(adminPage(["admin", "periodicos"]), "periodicos");
  assert.equal(adminPage(["admin", "cuentas"]), "cuentas");
  assert.equal(adminPage(["admin", "accesos"]), "accesos");
  assert.equal(adminPage(["admin", "correo"]), "correo");
  assert.equal(adminPage(["admin", "proxy"]), "proxy");
  assert.equal(adminPage(["admin", "ia"]), "ia");
  assert.equal(adminPage(["admin", "consumo"]), "consumo");
  assert.equal(adminPage(["admin", "estado"]), "recogida");
  assert.equal(adminPage(["admin", "otra"]), "recogida");
  assert.equal(adminPage(["ajustes"]), null);
  assert.equal(adminPage([]), null);
});

test("adminRedirect lleva las rutas viejas a Administración y Estado a su página", () => {
  assert.equal(adminRedirect(["consumo"]), "#/admin/consumo");
  assert.equal(adminRedirect(["cuentas"]), "#/admin/cuentas");
  assert.equal(adminRedirect(["admin", "estado"]), "#/estado");
  assert.equal(adminRedirect(["estado"]), null);
  assert.equal(adminRedirect(["ajustes"]), null);
  assert.equal(adminRedirect([]), null);
});

test("mailState distingue web, entorno y sin configurar", () => {
  assert.deepEqual(mailState({ configured: true, source: "web", address: "ana@gmail.com" }), {
    kind: "web",
    address: "ana@gmail.com",
    title: "Activo: invitaciones desde ana@gmail.com",
  });
  assert.deepEqual(mailState({ configured: true, source: "entorno", address: "env@gmail.com" }), {
    kind: "entorno",
    address: "env@gmail.com",
    title: "Activo por variables de entorno",
  });
  assert.deepEqual(mailState({ configured: false, source: null, address: null }), {
    kind: "none",
    address: null,
    title: "Sin configurar: las invitaciones se copian a mano",
  });
  assert.equal(mailState(null).kind, "none");
});

test("sourceUrlInput añade https y rechaza direcciones no válidas", () => {
  assert.deepEqual(sourceUrlInput("elsaltodiario.com"), {
    url: "https://elsaltodiario.com",
  });
  assert.deepEqual(sourceUrlInput("  https://www.elsaltodiario.com/portada  "), {
    url: "https://www.elsaltodiario.com/portada",
  });
  assert.equal(sourceUrlInput("").error, "Escribe la dirección de la portada.");
  assert.ok(sourceUrlInput("sin punto").error);
  assert.ok(sourceUrlInput("ftp://example.com").error);
  assert.ok(sourceUrlInput("sinpunto").error);
});

test("discoveryCard normaliza la muestra y las listas del descubrimiento", () => {
  const card = discoveryCard({
    id: "elsaltodiario",
    name: "El Salto",
    home_url: "https://elsaltodiario.com",
    rss_urls: ["https://elsaltodiario.com/feed"],
    scrape_home: true,
    notes: ["RSS: https://elsaltodiario.com/feed (34 artículos)"],
    sample: ["uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"],
    needs_proxy: true,
  });

  assert.equal(card.sample.length, 8);
  assert.equal(card.sample[7], "ocho");
  assert.deepEqual(card.notes, ["RSS: https://elsaltodiario.com/feed (34 artículos)"]);
  assert.equal(card.homeUrl, "https://elsaltodiario.com");
  assert.equal(card.needsProxy, true);
  assert.deepEqual(discoveryCard(null), {
    id: "",
    name: "",
    homeUrl: "",
    rssUrls: [],
    scrapeHome: false,
    selector: null,
    notes: [],
    needsProxy: false,
    sample: [],
  });
});

test("sourceFromDiscovery compone el cuerpo de POST /sources", () => {
  const body = sourceFromDiscovery(
    {
      id: "elsaltodiario",
      name: "El Salto",
      home_url: "https://elsaltodiario.com",
      rss_urls: ["https://elsaltodiario.com/feed"],
      scrape_home: true,
    },
    { name: "  El Salto ", category: "deportes" },
  );

  assert.deepEqual(body, {
    id: "elsaltodiario",
    name: "El Salto",
    category: "deportes",
    home_url: "https://elsaltodiario.com",
    rss_urls: ["https://elsaltodiario.com/feed"],
    scrape_home: true,
    selector: null,
  });
});

test("loadSourcesAdmin propaga el fallo del proxy en vez de ocultarlo", async () => {
  const api = {
    sources: async () => ({ items: [{ id: "medio" }] }),
    proxy: async () => {
      throw new Error("proxy caído");
    },
  };

  await assert.rejects(() => loadSourcesAdmin(api), /proxy caído/);
});

test("loadSourcesAdmin une fuentes y proxy cuando ambos responden", async () => {
  const proxy = { url: "https://proxy.example:8080", enabled: true };
  const data = await loadSourcesAdmin({
    sources: async () => ({ items: [{ id: "medio" }] }),
    proxy: async () => proxy,
  });

  assert.deepEqual(data, { items: [{ id: "medio" }], proxy });
});

test("loadMailAdmin propaga el fallo de los ajustes en vez de ocultarlo", async () => {
  const api = {
    mail: async () => ({ configured: false }),
    settings: async () => {
      throw new Error("ajustes caídos");
    },
  };

  await assert.rejects(() => loadMailAdmin(api), /ajustes caídos/);
});

test("loadMailAdmin une correo y ajustes cuando ambos responden", async () => {
  const settings = { alerts_email: true };
  const data = await loadMailAdmin({
    mail: async () => ({ configured: false }),
    settings: async () => settings,
  });

  assert.deepEqual(data, { mail: { configured: false }, settings });
});
