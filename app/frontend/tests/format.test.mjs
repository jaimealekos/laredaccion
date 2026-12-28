import test from "node:test";
import assert from "node:assert/strict";

import {
  bylineText,
  escapeHtml,
  relativeTime,
  updatedText,
} from "../js/format.js";

const NOW = Date.parse("2026-11-26T12:00:00Z");

test("relativeTime cubre minutos, horas, ayer y fecha corta", () => {
  assert.equal(relativeTime("2026-11-26T11:55:00Z", NOW), "hace 5 min");
  assert.equal(relativeTime("2026-11-26T09:00:00Z", NOW), "hace 3 h");
  assert.equal(relativeTime("2026-11-25T06:00:00Z", NOW), "ayer");
  assert.equal(relativeTime("2026-11-16T12:00:00Z", NOW), "16 nov");
});

test("relativeTime usa la fecha de Madrid, no la UTC", () => {
  // 2026-11-16T23:30Z son las 00:30 del 17 en Madrid.
  assert.equal(relativeTime("2026-11-16T23:30:00Z", NOW), "17 nov");
});

test("bylineText une medio y autor con un punto medio", () => {
  assert.equal(bylineText("El País", "Juan Pérez"), "El País · Juan Pérez");
  assert.equal(bylineText("  El País ", " Juan Pérez "), "El País · Juan Pérez");
});

test("bylineText omite el autor vacío o igual al medio", () => {
  assert.equal(bylineText("El País", null), "El País");
  assert.equal(bylineText("El País", ""), "El País");
  assert.equal(bylineText("El País", "El País"), "El País");
  assert.equal(bylineText("El País", "EL PAIS"), "El País");
});

test("bylineText compara sin mayúsculas ni tildes", () => {
  assert.equal(bylineText("El Pais", "El País"), "El Pais");
  assert.equal(bylineText("El País", "el país"), "El País");
  assert.equal(bylineText("", "Juan Pérez"), "Juan Pérez");
});

test("escapeHtml neutraliza los caracteres peligrosos", () => {
  assert.equal(
    escapeHtml('<a href="x">&\'</a>'),
    "&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;",
  );
});

test("updatedText antepone «actualizado» y vacío sin fecha", () => {
  assert.equal(updatedText("2026-11-26T11:48:00Z", NOW), "actualizado hace 12 min");
  assert.equal(updatedText("2026-11-26T11:59:30Z", NOW), "actualizado ahora mismo");
  assert.equal(updatedText(null, NOW), "");
  assert.equal(updatedText("no es fecha", NOW), "");
});
