import test from "node:test";
import assert from "node:assert/strict";

import {
  archiveCalendarDays,
  archiveDateLabel,
  archiveTimeLabel,
  groupArchiveByDay,
  nextSnapshotHour,
} from "../js/archive.js";

test("archiveTimeLabel da la hora de Madrid con dos dígitos", () => {
  assert.equal(archiveTimeLabel("2026-12-01T08:00:00+01:00"), "08:00");
  assert.equal(archiveTimeLabel("2026-12-01T20:00:00+01:00"), "20:00");
  assert.equal(archiveTimeLabel("no es fecha"), "");
  assert.equal(archiveTimeLabel(null), "");
});

test("archiveDateLabel da la fecha larga en Madrid", () => {
  assert.equal(
    archiveDateLabel("2026-12-01T20:00:00+01:00"),
    "martes, 1 de diciembre de 2026",
  );
});

test("groupArchiveByDay agrupa por día de Madrid y ordena de reciente a antiguo", () => {
  const days = groupArchiveByDay([
    { id: 1, slot: "2026-12-01T08:00:00+01:00" },
    { id: 2, slot: "2026-12-01T20:00:00+01:00" },
    { id: 3, slot: "2026-11-30T20:00:00+01:00" },
    { id: 4, slot: null },
  ]);

  assert.deepEqual(
    days.map((day) => [day.key, day.label, day.items.map((item) => item.id)]),
    [
      ["2026-12-01", "martes, 1 de diciembre de 2026", [2, 1]],
      ["2026-11-30", "lunes, 30 de noviembre de 2026", [3]],
    ],
  );
});

test("groupArchiveByDay devuelve lista vacía sin fotos", () => {
  assert.deepEqual(groupArchiveByDay([]), []);
  assert.deepEqual(groupArchiveByDay(null), []);
});

test("archiveCalendarDays mezcla días con fotos y días solo con resumen", () => {
  const days = archiveCalendarDays(
    [
      { id: 1, slot: "2026-12-01T08:00:00+01:00" },
      { id: 2, slot: "2026-12-01T20:00:00+01:00" },
    ],
    [{ day: "2026-12-01" }, { day: "2026-11-29" }, { day: "no es fecha" }],
  );

  assert.deepEqual(
    days.map((day) => [day.key, day.hasPhotos, day.hasDigest]),
    [
      ["2026-12-01", true, true],
      ["2026-11-29", false, true],
    ],
  );
  assert.equal(days[0].items.length, 2);
  assert.equal(days[1].label, "domingo, 29 de noviembre de 2026");
});

test("nextSnapshotHour da la próxima hora de foto de Madrid", () => {
  assert.equal(nextSnapshotHour("2026-12-01T01:00:00+01:00"), "02:00");
  assert.equal(nextSnapshotHour("2026-12-01T02:00:00+01:00"), "08:00");
  assert.equal(nextSnapshotHour("2026-12-01T09:00:00+01:00"), "14:00");
  assert.equal(nextSnapshotHour("2026-12-01T21:00:00+01:00"), "02:00");
  assert.equal(nextSnapshotHour("no es fecha"), "");
});
