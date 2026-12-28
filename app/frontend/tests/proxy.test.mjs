import test from "node:test";
import assert from "node:assert/strict";

import {
  PROXY_MODES,
  proxyActive,
  proxyCellClass,
  proxyMissingNote,
  proxyModeLabel,
  proxyPasswordState,
  proxyTagText,
  proxyTestText,
  proxyUntilText,
  proxyUrlInput,
  timelineLegend,
} from "../js/proxy.js";

function localIso(hour, minute = 0) {
  return new Date(2026, 11, 5, hour, minute, 0).toISOString();
}

test("proxyUrlInput acepta http y https con host, puerto y sin credenciales", () => {
  assert.deepEqual(proxyUrlInput("  https://proxy.example:8080  "), {
    url: "https://proxy.example:8080",
  });
  assert.deepEqual(proxyUrlInput("http://10.0.0.5:3128"), {
    url: "http://10.0.0.5:3128",
  });
});

test("proxyUrlInput rechaza vacío, espacios, esquema, puerto y credenciales", () => {
  assert.equal(proxyUrlInput("").error, "Escribe la dirección del proxy.");
  assert.ok(proxyUrlInput("https://proxy.example:8080 con espacio").error);
  assert.ok(proxyUrlInput("proxy.example:8080").error);
  assert.ok(proxyUrlInput("ftp://proxy.example:21").error);
  assert.ok(proxyUrlInput("https://proxy.example").error);
  assert.ok(proxyUrlInput("https://user:pass@proxy.example:8080").error);
  assert.ok(proxyUrlInput("https://proxy.example:99999").error);
});

test("los modos de descarga tienen su etiqueta y un valor por defecto", () => {
  assert.deepEqual(
    PROXY_MODES.map((mode) => mode.label),
    ["Directa", "Automática", "Siempre por proxy"],
  );
  assert.equal(proxyModeLabel("direct"), "Directa");
  assert.equal(proxyModeLabel("always"), "Siempre por proxy");
  assert.equal(proxyModeLabel("otro"), "Automática");
});

test("proxyUntilText muestra la hora local solo mientras está vigente", () => {
  const now = new Date(2026, 11, 5, 17, 0, 0).getTime();
  assert.equal(proxyUntilText(localIso(18, 5), now), "Por proxy hasta las 18:05");
  assert.equal(proxyUntilText(localIso(16), now), "");
  assert.equal(proxyUntilText(null, now), "");
  assert.equal(proxyUntilText("no es fecha", now), "");
});

test("proxyTagText marca los medios en always o con proxy_until vigente", () => {
  const now = new Date(2026, 11, 5, 17, 0, 0).getTime();
  assert.equal(proxyTagText({ proxy_mode: "always" }, now), "proxy");
  assert.equal(
    proxyTagText({ proxy_mode: "auto", proxy_until: localIso(18) }, now),
    "proxy",
  );
  assert.equal(
    proxyTagText({ proxy_mode: "auto", proxy_until: localIso(16) }, now),
    "",
  );
  assert.equal(proxyTagText({ proxy_mode: "direct" }, now), "");
  assert.equal(proxyTagText(null, now), "");
});

test("proxyActive y proxyCellClass separan el modo del intento concreto", () => {
  const now = new Date(2026, 11, 5, 17, 0, 0).getTime();
  assert.equal(proxyActive({ proxy_mode: "always" }, now), true);
  assert.equal(proxyActive({ proxy_mode: "direct" }, now), false);
  assert.equal(proxyCellClass({ proxy: true }), " is-proxy");
  assert.equal(proxyCellClass({ proxy: false }), "");
  assert.equal(proxyCellClass(null), "");
});

test("timelineLegend y proxyMissingNote usan los textos del contrato", () => {
  assert.equal(
    timelineLegend(),
    "verde correcta · rojo fallo · ámbar vacía · marca azul: por proxy",
  );
  assert.equal(
    proxyMissingNote(null),
    'Sin proxy configurado: "Automática" descarga directa',
  );
  assert.equal(
    proxyMissingNote({ url: "https://proxy.example:8080", enabled: true }),
    "",
  );
  assert.equal(
    proxyMissingNote({ url: "https://proxy.example:8080", enabled: false }),
    'Sin proxy configurado: "Automática" descarga directa',
  );
});

test("proxyPasswordState imita la etiqueta de las claves de IA", () => {
  assert.deepEqual(proxyPasswordState({ has_password: true, password_hint: "ab" }), {
    configured: true,
    text: "Guardada ··ab",
  });
  assert.deepEqual(proxyPasswordState({ has_password: true }), {
    configured: true,
    text: "Guardada",
  });
  assert.deepEqual(proxyPasswordState({ has_password: false }), {
    configured: false,
    text: "Sin contraseña",
  });
});

test("proxyTestText resume el resultado de Probar", () => {
  assert.equal(proxyTestText({ ok: true, latency_ms: 85 }), "Funciona · 85 ms");
  assert.equal(proxyTestText({ ok: true }), "Funciona");
  assert.equal(proxyTestText({ ok: false, error: "El proxy no responde" }), "El proxy no responde");
  assert.equal(proxyTestText({ ok: false }), "El proxy no responde");
});
