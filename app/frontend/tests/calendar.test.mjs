import test from "node:test";
import assert from "node:assert/strict";

import { monthGrid, monthLabel, monthOfKey, shiftMonth } from "../js/archive.js";

test("monthGrid empieza en lunes y rellena con null", () => {
  // Diciembre de 2026 empieza en martes y acaba en jueves.
  const weeks = monthGrid(2026, 12);
  assert.equal(weeks.length, 5);
  assert.equal(weeks[0][0], null);
  assert.deepEqual(weeks[0][1], { key: "2026-12-01", day: 1 });
  assert.deepEqual(weeks[4][3], { key: "2026-12-31", day: 31 });
  assert.equal(weeks[4][4], null);
  assert.ok(weeks.every((week) => week.length === 7));
});

test("monthGrid de un febrero que empieza en lunes ocupa cuatro semanas", () => {
  const weeks = monthGrid(2027, 2);
  assert.equal(weeks.length, 4);
  assert.equal(weeks[0][0].key, "2027-02-01");
  assert.equal(weeks[3][6].key, "2027-02-28");
});

test("shiftMonth cruza el año en ambos sentidos", () => {
  assert.deepEqual(shiftMonth(2026, 1, -1), { year: 2025, month: 12 });
  assert.deepEqual(shiftMonth(2026, 12, 1), { year: 2027, month: 1 });
  assert.deepEqual(shiftMonth(2026, 6, 0), { year: 2026, month: 6 });
});

test("monthOfKey y monthLabel", () => {
  assert.deepEqual(monthOfKey("2026-12-01"), { year: 2026, month: 12 });
  assert.equal(monthOfKey("mal"), null);
  assert.equal(monthLabel(2026, 12), "diciembre de 2026");
});
