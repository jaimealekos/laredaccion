import test from "node:test";
import assert from "node:assert/strict";

import { compareEntries, compareHeading } from "../js/compare.js";

function makeStory(articles) {
  return { articles };
}

test("compareEntries deja un artículo por medio en el orden de la historia", () => {
  const story = makeStory([
    { id: 1, source_id: 10, source_name: "El País", title: "A", url: "https://a" },
    { id: 2, source_id: 20, source_name: "ABC", title: "B", url: "https://b" },
    { id: 3, source_id: 10, source_name: "El País", title: "A bis", url: "https://a2" },
    { id: 4, source_id: 30, source_name: "El Mundo", title: "C", url: "https://c" },
  ]);

  assert.deepEqual(compareEntries(story), [
    { sourceId: 10, source: "El País", title: "A", url: "https://a" },
    { sourceId: 20, source: "ABC", title: "B", url: "https://b" },
    { sourceId: 30, source: "El Mundo", title: "C", url: "https://c" },
  ]);
});

test("compareEntries no muta la historia ni sus artículos", () => {
  const articles = [
    { id: 1, source_id: 10, source_name: "El País", title: "A", url: "https://a" },
    { id: 2, source_id: 10, source_name: "El País", title: "A bis", url: "https://a2" },
  ];
  const story = makeStory(articles);
  const before = structuredClone(story);

  compareEntries(story);

  assert.deepEqual(story, before);
  assert.equal(articles.length, 2);
});

test("compareEntries tolera historias, listas y artículos nulos", () => {
  assert.deepEqual(compareEntries(null), []);
  assert.deepEqual(compareEntries({}), []);
  assert.deepEqual(compareEntries({ articles: null }), []);
  assert.deepEqual(compareEntries({ articles: "no es una lista" }), []);
  assert.deepEqual(compareEntries(makeStory([null, undefined])), []);
  assert.deepEqual(compareEntries(makeStory([{ title: "Sin medio" }])), []);
});

test("compareEntries rellena con vacío los campos que falten", () => {
  assert.deepEqual(compareEntries(makeStory([{ source_id: 0 }])), [
    { sourceId: 0, source: "", title: "", url: "" },
  ]);
});

test("compareEntries unifica el mismo medio aunque venga con otro tipo", () => {
  const story = makeStory([
    { source_id: 10, source_name: "El País", title: "A", url: "https://a" },
    { source_id: "10", source_name: "El País", title: "A bis", url: "https://a2" },
  ]);

  assert.deepEqual(compareEntries(story), [
    { sourceId: 10, source: "El País", title: "A", url: "https://a" },
  ]);
});

test("compareHeading conjuga singular y plural", () => {
  assert.equal(compareHeading(1), "1 medio cuenta esta noticia");
  assert.equal(compareHeading(0), "0 medios cuentan esta noticia");
  assert.equal(compareHeading(2), "2 medios cuentan esta noticia");
  assert.equal(compareHeading(6), "6 medios cuentan esta noticia");
});
