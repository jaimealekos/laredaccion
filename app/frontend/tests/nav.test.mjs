import test from "node:test";
import assert from "node:assert/strict";

import { tabItems } from "../js/nav.js";

const views = [
  { key: "general", name: "Portada", builtin: true },
  { key: "nacional", name: "Nacional", builtin: true },
  { key: "internacional", name: "Internacional", builtin: true },
  { key: "deportes", name: "Deportes", builtin: true },
  { key: "para-mi", name: "Para mí", builtin: true },
  { key: "v7", name: "China", builtin: false },
];

const names = (items) => items.map((item) => item.key ?? item.page ?? item.kind);

test("las pestañas son las mismas con sesión o sin ella, sin vistas propias ni Entrar", () => {
  // Se pasa la cuenta a propósito: la barra no debe hacerle caso.
  for (const user of [null, { id: 1 }, { id: 1, is_admin: true }]) {
    const { left, right } = tabItems({ views, user });
    assert.deepEqual(names(left), [
      "general",
      "nacional",
      "internacional",
      "deportes",
      "opinion",
      "editorial",
      "separator",
      "papers",
    ]);
    assert.deepEqual(
      left.slice(0, 4).map((item) => item.name),
      ["Portada", "Nacional", "Internacional", "Deportes"],
    );
    assert.equal(
      left.findIndex((item) => item.page === "editorial"),
      left.findIndex((item) => item.page === "opinion") + 1,
    );
    assert.equal(left.find((item) => item.page === "editorial").label, "Editorial");
    assert.ok(
      left.findIndex((item) => item.page === "editorial") <
        left.findIndex((item) => item.kind === "separator"),
    );
    assert.deepEqual(names(right), ["archivo", "resumen", "acerca"]);
  }
});

test("sin vistas cargadas quedan Opinión, Editorial y Periódicos", () => {
  assert.deepEqual(names(tabItems().left), [
    "opinion",
    "editorial",
    "separator",
    "papers",
  ]);
});

test("con Termómetro disponible va justo detrás de Editorial y antes del separador", () => {
  const { left } = tabItems({ views, user: null, thermometer: true });
  assert.deepEqual(names(left), [
    "general",
    "nacional",
    "internacional",
    "deportes",
    "opinion",
    "editorial",
    "termometro",
    "separator",
    "papers",
  ]);
  const item = left.find((entry) => entry.page === "termometro");
  assert.deepEqual(item, { kind: "page", page: "termometro", label: "Termómetro" });
  assert.equal(names(tabItems({ views, user: null }).left).includes("termometro"), false);
});
