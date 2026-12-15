import test from "node:test";
import assert from "node:assert/strict";

import { tabItems } from "../js/nav.js";

const views = [
  { key: "general", name: "Portada", builtin: true },
  { key: "deportes", name: "Deportes", builtin: true },
  { key: "para-mi", name: "Para mí", builtin: true },
  { key: "v7", name: "China", builtin: false },
];

test("sin sesión: ni Para mí, ni vistas propias, ni +, ni Ajustes; sí Entrar", () => {
  const { left, right } = tabItems({ views, user: null });

  assert.deepEqual(
    left.map((item) => item.kind === "page" ? item.page : item.kind),
    ["view", "papers", "view", "opinion"],
  );
  assert.deepEqual(
    left.filter((item) => item.kind === "view").map((item) => item.key),
    ["general", "deportes"],
  );
  assert.equal(left.some((item) => item.kind === "add"), false);
  assert.equal(left.some((item) => item.kind === "separator"), false);
  assert.deepEqual(
    right.filter((item) => item.kind === "page").map((item) => item.page),
    ["archivo", "ranking", "resumen", "entrar"],
  );
  assert.equal(right.some((item) => item.page === "ajustes"), false);
});

test("con sesión salen Para mí, las vistas propias, + y Ajustes", () => {
  const { left, right } = tabItems({ views, user: { id: 1 } });

  assert.equal(left.some((item) => item.key === "para-mi"), true);
  assert.equal(left.some((item) => item.key === "v7"), true);
  assert.equal(left.at(-1).kind, "add");
  assert.equal(left.at(-1).disabled, false);
  assert.equal(right.some((item) => item.page === "ajustes"), true);
  assert.equal(right.some((item) => item.page === "entrar"), false);
  assert.equal(right.at(-2).kind, "separator");
  assert.equal(right.at(-1).page, "ajustes");
});

test("Estado solo con administrador y entre Resumen y Ajustes", () => {
  const admin = tabItems({ views, user: { id: 1, is_admin: true } }).right;
  assert.deepEqual(
    admin.filter((item) => item.kind === "page").map((item) => item.page),
    ["archivo", "ranking", "resumen", "estado", "ajustes"],
  );
  assert.deepEqual(admin.slice(-3), [
    { kind: "page", page: "estado", label: "Estado" },
    { kind: "separator" },
    { kind: "page", page: "ajustes", label: "Ajustes" },
  ]);

  const normal = tabItems({ views, user: { id: 1 } }).right;
  assert.equal(normal.some((item) => item.page === "estado"), false);
});

test("sin IA el + queda deshabilitado", () => {
  const { left } = tabItems({ views, user: { id: 1 }, aiEnabled: false });
  const add = left.find((item) => item.kind === "add");
  assert.deepEqual(add, { kind: "add", disabled: true });
});
