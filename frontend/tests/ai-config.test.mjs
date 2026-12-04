import test from "node:test";
import assert from "node:assert/strict";

import {
  capabilityText,
  filterModels,
  keyState,
  modelLabel,
  parseBudget,
  priceText,
  visibleModelId,
} from "../js/ai-config.js";

test("keyState distingue web, entorno y sin clave", () => {
  assert.deepEqual(keyState({ configured: true, source: "web", hint: "a1b2" }), {
    kind: "web",
    text: "Guardada en la web ··a1b2",
  });
  assert.deepEqual(keyState({ configured: true, source: "env", hint: "a1b2" }), {
    kind: "env",
    text: "Del entorno ··a1b2",
  });
  assert.deepEqual(keyState({ configured: false, source: null, hint: null }), {
    kind: "none",
    text: "Sin clave",
  });
  assert.equal(keyState(null).kind, "none");
});

test("capabilityText dice qué ofrece cada proveedor", () => {
  assert.equal(capabilityText({ chat: true, embeddings: true }), "Chat y embeddings");
  assert.equal(capabilityText({ chat: true, embeddings: false }), "Solo chat");
  assert.equal(capabilityText(null), "Solo chat");
});

test("priceText formatea dólares por millón y admite precios desconocidos", () => {
  assert.equal(priceText(0.15, 0.6), "0,15 $ / 0,60 $ por millón");
  assert.equal(priceText(0.003, 1.98), "0,003 $ / 1,98 $ por millón");
  assert.equal(priceText(0, 0), "0,00 $ / 0,00 $ por millón");
  assert.equal(priceText(null, 0.6), "precio desconocido");
  assert.equal(priceText(0.15, undefined), "precio desconocido");
  assert.equal(priceText("x", 1), "precio desconocido");
});

test("modelLabel une nombre y precio", () => {
  assert.equal(
    modelLabel({
      id: "deepseek-v4.1-flash",
      name: "DeepSeek V4.1 Flash",
      input_usd_m: 0.15,
      output_usd_m: 0.6,
    }),
    "DeepSeek V4.1 Flash — 0,15 $ / 0,60 $ por millón",
  );
  assert.equal(modelLabel({ id: "sin-nombre" }), "sin-nombre — precio desconocido");
});

test("filterModels busca por nombre e identificador sin distinguir mayúsculas ni tildes", () => {
  const models = [
    { id: "deepseek-flash", name: "DeepSeek Flash" },
    { id: "qwen/qwen3-embedding-8b", name: "Qwen3 Embedding 8B" },
    { id: "claude-sonet-5", name: "Claude Sonét 5" },
  ];

  assert.deepEqual(
    filterModels(models, "flash").map((model) => model.id),
    ["deepseek-flash"],
  );
  assert.deepEqual(
    filterModels(models, "QWEN").map((model) => model.id),
    ["qwen/qwen3-embedding-8b"],
  );
  assert.deepEqual(
    filterModels(models, "sonet").map((model) => model.id),
    ["claude-sonet-5"],
  );
  assert.equal(filterModels(models, "").length, 3);
  assert.equal(filterModels(models, "   ").length, 3);
  assert.deepEqual(filterModels(models, "zzz"), []);
  assert.deepEqual(filterModels(null, "x"), []);
});

test("visibleModelId conserva el elegido y si desaparece usa el primero", () => {
  const list = [{ id: "a" }, { id: "b" }];

  assert.equal(visibleModelId(list, "b"), "b");
  assert.equal(visibleModelId(list, "z"), "a");
  assert.equal(visibleModelId([], "b"), "");
  assert.equal(visibleModelId(null, "b"), "");
});

test("parseBudget acepta vacío y números positivos, con coma o punto", () => {
  assert.deepEqual(parseBudget(""), { value: null });
  assert.deepEqual(parseBudget("   "), { value: null });
  assert.deepEqual(parseBudget(null), { value: null });
  assert.deepEqual(parseBudget("12,5"), { value: 12.5 });
  assert.deepEqual(parseBudget("12.5"), { value: 12.5 });
  assert.deepEqual(parseBudget(20), { value: 20 });
});

test("parseBudget rechaza cero, negativos y texto", () => {
  for (const raw of ["0", "-1", "abc", "1,2,3"]) {
    assert.deepEqual(parseBudget(raw), {
      error: "Escribe un presupuesto mayor que cero o déjalo vacío.",
    });
  }
});
