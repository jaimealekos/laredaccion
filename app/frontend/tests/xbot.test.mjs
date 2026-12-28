import test from "node:test";
import assert from "node:assert/strict";

import {
  botStatus,
  credentialHint,
  dailyLimitValue,
  queueStatusClass,
  queueStatusLabel,
  storyMinValue,
  xFormPayload,
} from "../js/xbot.js";

test("botStatus distingue activo, sin credenciales y desactivado", () => {
  assert.equal(
    botStatus({ active: false, has_credentials: false }),
    "Desactivado: faltan las credenciales",
  );
  assert.equal(botStatus({ active: true, has_credentials: true }), "Activo");
  assert.equal(botStatus({ active: false, has_credentials: true }), "Desactivado");
  assert.equal(botStatus(null), "Desactivado: faltan las credenciales");
});

test("credentialHint muestra solo los últimos cuatro caracteres", () => {
  assert.equal(credentialHint({ api_key: "HBog" }, "api_key"), "Guardada ··HBog");
  assert.equal(credentialHint({ api_key: null }, "api_key"), "Sin guardar");
  assert.equal(credentialHint(null, "access_token"), "Sin guardar");
});

test("la cola traduce estados y elige el chip", () => {
  assert.equal(queueStatusLabel("pending"), "Pendiente");
  assert.equal(queueStatusLabel("sent"), "Enviado");
  assert.equal(queueStatusLabel("failed"), "Fallido");
  assert.equal(queueStatusLabel("discarded"), "Descartado");
  assert.equal(queueStatusLabel("otro"), "otro");
  assert.match(queueStatusClass("sent"), /badge-ok/);
  assert.match(queueStatusClass("pending"), /badge-warn/);
});

test("dailyLimitValue acepta solo enteros de 0 a 1000", () => {
  assert.equal(dailyLimitValue("10"), 10);
  assert.equal(dailyLimitValue(0), 0);
  assert.equal(dailyLimitValue("1000"), 1000);
  assert.equal(dailyLimitValue("1.5"), null);
  assert.equal(dailyLimitValue("-1"), null);
  assert.equal(dailyLimitValue("1001"), null);
  assert.equal(dailyLimitValue(""), null);
});

test("xFormPayload omite credenciales vacías y conserva el límite", () => {
  assert.deepEqual(
    xFormPayload({
      apiKey: " clave ",
      apiSecret: "",
      accessToken: "token",
      accessSecret: "   ",
      dailyLimit: "12",
    }),
    { api_key: "clave", access_token: "token", daily_limit: 12 },
  );
  assert.deepEqual(xFormPayload({ dailyLimit: "mal" }), {});
});

test("storyMinValue acepta solo enteros de 1 a 100", () => {
  assert.equal(storyMinValue("8"), 8);
  assert.equal(storyMinValue("1"), 1);
  assert.equal(storyMinValue("100"), 100);
  assert.equal(storyMinValue("0"), null);
  assert.equal(storyMinValue("101"), null);
  assert.equal(storyMinValue("2.5"), null);
  assert.equal(storyMinValue(""), null);
});
