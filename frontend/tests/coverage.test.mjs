import test from "node:test";
import assert from "node:assert/strict";

import {
  absentOnlyLabels,
  coverageSummary,
  titleVersions,
} from "../js/coverage.js";

const coverage = [
  {
    ideology: "izquierda",
    label: "Izquierda",
    present: [{ source_id: "elpais", source_name: "El País" }],
    absent: [],
  },
  {
    ideology: "centroderecha",
    label: "Centroderecha",
    present: [],
    absent: [{ source_id: "abc", source_name: "ABC" }],
  },
  {
    ideology: "derecha",
    label: "Derecha",
    present: [{ source_id: "elmundo", source_name: "El Mundo" }],
    absent: [{ source_id: "okdiario", source_name: "Okdiario" }],
  },
];

test("coverageSummary cuenta medios presentes y ausentes sin repetir", () => {
  assert.deepEqual(coverageSummary(coverage), { present: 2, total: 4 });
  assert.deepEqual(coverageSummary(null), { present: 0, total: 0 });
});

test("absentOnlyLabels solo devuelve líneas sin ningún medio presente", () => {
  assert.deepEqual(absentOnlyLabels(coverage), ["Centroderecha"]);
  assert.deepEqual(absentOnlyLabels([]), []);
});

test("titleVersions marca la última versión como actual", () => {
  const article = {
    title_changed: true,
    title_versions: [
      { title: "Antes", seen_at: "2026-12-13T09:00:00+00:00" },
      { title: "Ahora", seen_at: "2026-12-13T10:00:00+00:00" },
    ],
  };

  assert.deepEqual(titleVersions(article), [
    {
      title: "Antes",
      seenAt: "2026-12-13T09:00:00+00:00",
      isCurrent: false,
    },
    {
      title: "Ahora",
      seenAt: "2026-12-13T10:00:00+00:00",
      isCurrent: true,
    },
  ]);
  assert.deepEqual(titleVersions({ title_changed: false }), []);
});

test("absentOnlyLabels no nombra la línea «Sin asignar»", () => {
  const lines = [
    { ideology: null, label: "Sin asignar", present: [], absent: [{ source_id: "a" }] },
  ];
  assert.deepEqual(absentOnlyLabels(lines), []);
});
