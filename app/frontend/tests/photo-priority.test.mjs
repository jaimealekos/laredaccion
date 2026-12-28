import test from "node:test";
import assert from "node:assert/strict";

import {
  addTag,
  cleanEntries,
  edgeScrollSpeed,
  enterPriority,
  entryKey,
  leavePriority,
  moveEntry,
  priorityModel,
  removeEntry,
} from "../js/photo-priority.js";

const SOURCES = [
  { id: "c", name: "Gamma" },
  { id: "a", name: "Alfa" },
  { id: "b", name: "Beta" },
];

test("priorityModel numera lo guardado y deja los demás medios alfabéticos", () => {
  const model = priorityModel(
    [
      { type: "tag", text: "Reuters" },
      { type: "source", id: "b" },
    ],
    SOURCES,
  );

  assert.deepEqual(
    model.priority.map((row) => [row.number, row.type, row.name]),
    [
      [1, "tag", "Reuters"],
      [2, "source", "Beta"],
    ],
  );
  assert.deepEqual(
    model.automatic.map((row) => row.id),
    ["a", "c"],
  );
  assert.deepEqual(priorityModel([], SOURCES).priority, []);
});

test("cleanEntries descarta medios desconocidos y repetidos", () => {
  assert.deepEqual(
    cleanEntries(
      [
        { type: "source", id: "b", name: "Beta" },
        { type: "tag", text: "  Associated   Press " },
        { type: "source", id: "b" },
        { type: "tag", text: "associated press" },
        { type: "source", id: "fuera" },
      ],
      SOURCES,
    ),
    [
      { type: "source", id: "b" },
      { type: "tag", text: "Associated Press" },
    ],
  );
});

test("addTag limpia espacios y rechaza etiqueta repetida sin distinguir mayúsculas ni tildes", () => {
  const initial = [{ type: "tag", text: "AFP" }];

  const repeated = addTag(initial, "  afp ");
  assert.ok(repeated.error);
  assert.deepEqual(repeated.entries, initial);

  const withAccent = addTag([{ type: "tag", text: "España" }], "espana");
  assert.ok(withAccent.error);

  const added = addTag(initial, "  Associated   Press ");
  assert.equal(added.error, null);
  assert.deepEqual(added.entries, [
    { type: "tag", text: "AFP" },
    { type: "tag", text: "Associated Press" },
  ]);
});

test("addTag valida longitud y que tenga letra o número", () => {
  assert.ok(addTag([], "a").error);
  assert.ok(addTag([], "x".repeat(61)).error);
  assert.ok(addTag([], "!!").error);
  assert.equal(addTag([], "AP").error, null);
  assert.equal(addTag([], "123").error, null);
});

test("mover un medio cruza la línea en ambos sentidos y una etiqueta no la cruza", () => {
  const initial = [
    { type: "tag", text: "Reuters" },
    { type: "source", id: "b" },
  ];

  const up = enterPriority(initial, "c", 0);
  assert.deepEqual(
    up.map((entry) => entryKey(entry)),
    ["source:c", "tag:reuters", "source:b"],
  );

  const down = leavePriority(up, entryKey({ type: "source", id: "c" }));
  assert.deepEqual(down, initial);

  const tagKey = entryKey({ type: "tag", text: "Reuters" });
  assert.deepEqual(leavePriority(initial, tagKey), initial);
  assert.deepEqual(
    moveEntry(initial, tagKey, 99).map((entry) => entryKey(entry)),
    ["source:b", "tag:reuters"],
  );
});

test("removeEntry quita etiquetas y medios por su clave", () => {
  const entries = [
    { type: "tag", text: "AFP" },
    { type: "source", id: "a" },
  ];

  assert.deepEqual(removeEntry(entries, "tag:afp"), [{ type: "source", id: "a" }]);
  assert.deepEqual(removeEntry(entries, "source:a"), [{ type: "tag", text: "AFP" }]);
});

test("edgeScrollSpeed solo desplaza cerca de los bordes, y más cuanto más cerca", () => {
  assert.ok(edgeScrollSpeed(400, 800) === 0);
  assert.equal(edgeScrollSpeed(0, 800), -16);
  assert.equal(edgeScrollSpeed(-50, 800), -16);
  assert.equal(edgeScrollSpeed(800, 800), 16);
  assert.equal(edgeScrollSpeed(760, 800), 8);
});
