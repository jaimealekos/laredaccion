import test from "node:test";
import assert from "node:assert/strict";

import {
  weekHref,
  weekRange,
  weekRangeLabel,
  weekTitle,
  weeksNewestFirst,
} from "../js/weekly.js";

test("weekRange abarca del lunes al domingo", () => {
  assert.deepEqual(weekRange("2026-12-13"), {
    start: "2026-12-07",
    end: "2026-12-13",
  });
  assert.equal(weekRange("2026-13-40"), null);
});

test("el rótulo junta el día y el mes cuando no cambian", () => {
  assert.equal(
    weekRangeLabel("2026-12-13"),
    "Semana del 7 al 13 de diciembre",
  );
  assert.equal(
    weekRangeLabel("2026-11-05"),
    "Semana del 30 de octubre al 5 de noviembre",
  );
});

test("weekTitle usa el rótulo en minúsculas", () => {
  assert.equal(
    weekTitle("2026-12-13"),
    "Lo más contado de la semana del 7 al 13 de diciembre",
  );
  assert.equal(weekTitle("no-es-fecha"), "Lo más contado de la semana");
});

test("weekHref apunta al último o a un día concreto", () => {
  assert.equal(weekHref(), "#/resumen/semana");
  assert.equal(weekHref("2026-12-13"), "#/resumen/semana/2026-12-13");
});

test("weeksNewestFirst ordena sin mutar la lista", () => {
  const items = [
    { day: "2026-11-29" },
    { day: "2026-12-13" },
    { day: "2026-12-06" },
  ];
  assert.deepEqual(
    weeksNewestFirst(items).map((item) => item.day),
    ["2026-12-13", "2026-12-06", "2026-11-29"],
  );
  assert.equal(items[0].day, "2026-11-29");
  assert.deepEqual(weeksNewestFirst(null), []);
});
