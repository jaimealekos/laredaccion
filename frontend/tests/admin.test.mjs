import test from "node:test";
import assert from "node:assert/strict";

import {
  adminPage,
  adminRedirect,
  discoveryCard,
  mailState,
  sourceFromDiscovery,
  sourceUrlInput,
} from "../js/admin.js";

test("adminPage reconoce las secciones y cae en Recogida y archivo", () => {
  assert.equal(adminPage(["admin"]), "recogida");
  assert.equal(adminPage(["admin", "periodicos"]), "periodicos");
  assert.equal(adminPage(["admin", "cuentas"]), "cuentas");
  assert.equal(adminPage(["admin", "correo"]), "correo");
  assert.equal(adminPage(["admin", "ia"]), "ia");
  assert.equal(adminPage(["admin", "consumo"]), "consumo");
  assert.equal(adminPage(["admin", "estado"]), "estado");
  assert.equal(adminPage(["admin", "otra"]), "recogida");
  assert.equal(adminPage(["ajustes"]), null);
  assert.equal(adminPage([]), null);
});

test("adminRedirect lleva las rutas viejas a Administración", () => {
  assert.equal(adminRedirect(["consumo"]), "#/admin/consumo");
  assert.equal(adminRedirect(["estado"]), "#/admin/estado");
  assert.equal(adminRedirect(["cuentas"]), "#/admin/cuentas");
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
  });

  assert.equal(card.sample.length, 8);
  assert.equal(card.sample[7], "ocho");
  assert.deepEqual(card.notes, ["RSS: https://elsaltodiario.com/feed (34 artículos)"]);
  assert.equal(card.homeUrl, "https://elsaltodiario.com");
  assert.deepEqual(discoveryCard(null), {
    id: "",
    name: "",
    homeUrl: "",
    rssUrls: [],
    scrapeHome: false,
    selector: null,
    notes: [],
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
