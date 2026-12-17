import test from "node:test";
import assert from "node:assert/strict";

import {
  displayHref,
  displayStandfirst,
  displayTitle,
  generatedTitle,
  groupSources,
  publicationOrder,
  showsTitleChanged,
  storyRedaction,
} from "../js/headlines.js";

const lead = {
  id: 3,
  source_id: "elpais",
  source_name: "El País",
  title: "Titular del medio",
  url: "https://elpais.example/3",
  title_changed: true,
};

test("displayTitle usa el titular generado y enlaza a la historia", () => {
  const story = {
    id: 7,
    title: "Titular del primer medio",
    lead,
    generated_title: {
      text: "Titular generado por la IA",
      generated_at: "2026-12-13T10:00:00+00:00",
    },
  };

  assert.equal(generatedTitle(story), "Titular generado por la IA");
  assert.equal(displayTitle(story), "Titular generado por la IA");
  assert.equal(displayHref(story), "#/historia/7");
  assert.equal(showsTitleChanged(story), false);
});

test("sin titular generado se mantiene el del lead y enlaza a la ficha", () => {
  const story = { id: 7, title: "Titular del primer medio", lead };

  assert.equal(generatedTitle(story), null);
  assert.equal(displayTitle(story), "Titular del primer medio");
  assert.equal(displayHref(story), "#/historia/7");
  assert.equal(showsTitleChanged(story), true);
});

test("publicationOrder ordena por llegada y desempata por medio", () => {
  const articles = [
    { source_name: "ABC", source_first_seen: "2026-12-14T10:05:00Z" },
    { source_name: "El País", source_first_seen: "2026-12-14T10:00:00Z" },
    { source_name: "El Mundo", source_first_seen: "2026-12-14T10:00:00Z" },
  ];

  assert.deepEqual(
    publicationOrder(articles).map((article) => article.source_name),
    ["El Mundo", "El País", "ABC"],
  );
  assert.deepEqual(publicationOrder(null), []);
});

test("groupSources conserva el orden de articles y no repite medios", () => {
  const story = {
    articles: [
      { id: 1, source_id: "elpais", source_name: "El País", url: "a" },
      { id: 2, source_id: "abc", source_name: "ABC", url: "b" },
      { id: 3, source_id: "elpais", source_name: "El País", url: "c" },
      { id: 4, source_id: "elmundo", source_name: "El Mundo", url: "d" },
    ],
  };

  assert.deepEqual(groupSources(story), [
    { sourceId: "elpais", sourceName: "El País", articleId: 1, url: "a" },
    { sourceId: "abc", sourceName: "ABC", articleId: 2, url: "b" },
    { sourceId: "elmundo", sourceName: "El Mundo", articleId: 4, url: "d" },
  ]);
  assert.deepEqual(groupSources(null), []);
});

test("la redacción propia manda en titular y entradilla sobre lo demás", () => {
  const story = {
    id: 8,
    title: "Titular del medio",
    summary: "Entradilla RSS",
    lead,
    generated_title: { text: "Titular generado", generated_at: "2026-12-16T10:00:00Z" },
    redaccion: {
      headline: "Titular de La Redacción",
      standfirst: "Entradilla redactada.",
      paragraphs: ["Primer párrafo."],
    },
  };

  assert.equal(storyRedaction(story).headline, "Titular de La Redacción");
  assert.equal(displayTitle(story), "Titular de La Redacción");
  assert.equal(displayStandfirst(story), "Entradilla redactada.");
  assert.equal(showsTitleChanged(story), false);
  assert.equal(displayStandfirst({ total: "sin nada" }), "");
  assert.equal(displayStandfirst({ summary: "Resumen actual", lead }), "Resumen actual");
  assert.equal(storyRedaction({ redaccion: { headline: "Sin cuerpo" } }), null);
});
