import test from "node:test";
import assert from "node:assert/strict";

import {
  estimateTextHeight,
  packStories,
  planImageRelocation,
  storyImage,
  storyImages,
} from "../js/layout.js";

function makeStory(id, { title = "Titular corto", summary = null, image = null, articles = [] } = {}) {
  return {
    id,
    lead: { id: `${id}-lead`, title, summary, image },
    articles,
  };
}

test("storyImage usa la imagen del lead", () => {
  const story = makeStory("a", {
    image: "https://img.example/lead.jpg",
    articles: [{ image: "https://img.example/otra.jpg" }],
  });

  assert.equal(storyImage(story), "https://img.example/lead.jpg");
});

test("storyImage recurre al primer artículo con imagen", () => {
  const story = makeStory("a", {
    articles: [{ image: null }, { image: "https://img.example/1.jpg" }, { image: "https://img.example/2.jpg" }],
  });

  assert.equal(storyImage(story), "https://img.example/1.jpg");
});

test("storyImage devuelve null si ni el lead ni los artículos tienen imagen", () => {
  const story = makeStory("a", { articles: [{ image: null }, {}] });

  assert.equal(storyImage(story), null);
});

test("storyImages da las candidatas en orden, sin repetidos y solo http(s)", () => {
  const story = makeStory("a", {
    image: "https://img.example/lead.jpg",
    articles: [
      { image: "https://img.example/lead.jpg" },
      { image: "http://img.example/1.jpg" },
      { image: "/relativa.jpg" },
      { image: "" },
      { image: null },
      { image: "ftp://img.example/3.jpg" },
      { image: "https://img.example/2.jpg" },
    ],
  });

  assert.deepEqual(storyImages(story), [
    "https://img.example/lead.jpg",
    "http://img.example/1.jpg",
    "https://img.example/2.jpg",
  ]);
});

test("storyImages usa story.photos si es una lista", () => {
  const story = {
    lead: { image: "https://img.example/lead.jpg" },
    articles: [{ image: "https://img.example/articulo.jpg" }],
    photos: [
      { url: "https://img.example/prioritaria.jpg" },
      { url: "https://img.example/prioritaria.jpg" },
      { url: "/relativa.jpg" },
      { url: "https://img.example/segunda.jpg" },
    ],
  };

  assert.deepEqual(storyImages(story), [
    "https://img.example/prioritaria.jpg",
    "https://img.example/segunda.jpg",
  ]);
  assert.deepEqual(storyImages({ ...story, photos: [] }), []);
});

test("storyImages sin photos se comporta como hoy", () => {
  const story = makeStory("a", {
    image: "https://img.example/lead.jpg",
    articles: [{ image: "https://img.example/otra.jpg" }],
  });

  assert.deepEqual(storyImages(story), [
    "https://img.example/lead.jpg",
    "https://img.example/otra.jpg",
  ]);
});

test("storyImage descarta la imagen relativa del lead y usa la del artículo", () => {
  const story = makeStory("a", {
    image: "/relativa.jpg",
    articles: [{ image: "https://img.example/articulo.jpg" }],
  });

  assert.equal(storyImage(story), "https://img.example/articulo.jpg");
});

test("storyImage devuelve null si todas las imágenes son relativas", () => {
  const story = makeStory("a", {
    image: "/lead.jpg",
    articles: [{ image: "imagen.jpg" }, { image: "" }],
  });

  assert.equal(storyImage(story), null);
});

test("estimateTextHeight suma líneas de titular y resumen", () => {
  assert.equal(estimateTextHeight(makeStory("a", { title: "x".repeat(38) })), 3.9 + 1.1);
  assert.equal(
    estimateTextHeight(makeStory("a", { title: "x".repeat(39), summary: "resumen" })),
    3.9 + 1.1 * 2 + 3.2,
  );
});

test("packStories deja como tarjetas todas las historias con imagen", () => {
  const stories = ["a", "b", "c"].map((id) =>
    makeStory(id, { image: `https://img.example/${id}.jpg` }),
  );

  const cells = packStories(stories);

  assert.deepEqual(cells.map((cell) => cell.kind), ["card", "card", "card"]);
  assert.deepEqual(cells.map((cell) => cell.story.id), ["a", "b", "c"]);
});

test("packStories apila dos historias sin imagen seguidas", () => {
  const stories = [makeStory("a"), makeStory("b")];

  const cells = packStories(stories);

  assert.equal(cells.length, 1);
  assert.equal(cells[0].kind, "stack");
  assert.deepEqual(cells[0].stories.map((story) => story.id), ["a", "b"]);
});

test("packStories incorpora a la pila una historia a 3 posiciones", () => {
  const stories = [
    makeStory("a"),
    makeStory("b", { image: "https://img.example/b.jpg" }),
    makeStory("c", { image: "https://img.example/c.jpg" }),
    makeStory("d"),
  ];

  const cells = packStories(stories);

  assert.equal(cells.length, 3);
  assert.equal(cells[0].kind, "stack");
  assert.deepEqual(cells[0].stories.map((story) => story.id), ["a", "d"]);
  assert.deepEqual(cells.slice(1).map((cell) => cell.story.id), ["b", "c"]);
});

test("packStories no busca historias a más de 6 posiciones", () => {
  const stories = [
    makeStory("a"),
    ...["b", "c", "d", "e", "f", "g"].map((id) =>
      makeStory(id, { image: `https://img.example/${id}.jpg` }),
    ),
    makeStory("h"),
  ];

  const cells = packStories(stories);

  assert.deepEqual(cells.map((cell) => cell.kind), [
    "card",
    "card",
    "card",
    "card",
    "card",
    "card",
    "card",
    "card",
  ]);
  assert.deepEqual(cells.map((cell) => cell.story.id), ["a", "b", "c", "d", "e", "f", "g", "h"]);
});

test("packStories no pasa de 3 historias por pila", () => {
  const stories = ["a", "b", "c", "d"].map((id) => makeStory(id));

  const cells = packStories(stories);

  assert.equal(cells.length, 2);
  assert.equal(cells[0].kind, "stack");
  assert.deepEqual(cells[0].stories.map((story) => story.id), ["a", "b", "c"]);
  assert.equal(cells[1].kind, "card");
  assert.equal(cells[1].story.id, "d");
});

test("packStories deja 2 historias cuando los textos no caben", () => {
  const title = "T".repeat(39);
  const stories = ["a", "b", "c"].map((id) => makeStory(id, { title, summary: "resumen" }));

  const cells = packStories(stories);

  assert.equal(cells.length, 2);
  assert.equal(cells[0].kind, "stack");
  assert.deepEqual(cells[0].stories.map((story) => story.id), ["a", "b"]);
  assert.equal(cells[1].kind, "card");
  assert.equal(cells[1].story.id, "c");
});

test("packStories devuelve como tarjeta una sola historia sin imagen", () => {
  const cells = packStories([makeStory("a")]);

  assert.equal(cells.length, 1);
  assert.equal(cells[0].kind, "card");
  assert.equal(cells[0].story.id, "a");
});

test("packStories no pierde ni duplica historias", () => {
  const stories = [
    makeStory("a"),
    makeStory("b", { image: "https://img.example/b.jpg" }),
    makeStory("c"),
    makeStory("d", { image: "https://img.example/d.jpg" }),
    makeStory("e"),
    makeStory("f"),
    makeStory("g", { image: "https://img.example/g.jpg" }),
    makeStory("h"),
  ];

  const cells = packStories(stories);
  const flattened = cells.flatMap((cell) =>
    cell.kind === "stack" ? cell.stories : [cell.story],
  );

  assert.equal(flattened.length, stories.length);
  assert.deepEqual(
    flattened.map((story) => story.id).sort(),
    stories.map((story) => story.id).sort(),
  );
});

function descriptor(id, { hasImage = false, inStack = false } = {}) {
  return { id, hasImage, inStack };
}

test("planImageRelocation junta dos tarjetas sueltas sin imagen posteriores", () => {
  const descriptors = [
    descriptor("antes"),
    descriptor("a"),
    descriptor("b", { hasImage: true }),
    descriptor("c"),
  ];

  assert.deepEqual(planImageRelocation(descriptors, "a"), { anchorId: "a", moveIds: ["c"] });
});

test("planImageRelocation no toca tarjetas dentro de una pila", () => {
  const descriptors = [
    descriptor("a"),
    descriptor("b", { inStack: true }),
    descriptor("c", { inStack: true }),
  ];

  assert.equal(planImageRelocation(descriptors, "a"), null);
  assert.equal(
    planImageRelocation([descriptor("a", { inStack: true }), descriptor("b")], "a"),
    null,
  );
});

test("planImageRelocation sin alturas une como máximo dos tarjetas", () => {
  const descriptors = ["a", "b", "c", "d"].map((id) => descriptor(id));

  assert.deepEqual(planImageRelocation(descriptors, "a"), { anchorId: "a", moveIds: ["b"] });
});

test("planImageRelocation con alturas respeta MAX_STACK", () => {
  const descriptors = ["a", "b", "c", "d"].map((id) => descriptor(id));
  const heights = new Map(["a", "b", "c", "d"].map((id) => [id, 1]));

  assert.deepEqual(planImageRelocation(descriptors, "a", { heights }), {
    anchorId: "a",
    moveIds: ["b", "c"],
  });
});

test("planImageRelocation con alturas respeta STACK_TARGET", () => {
  const descriptors = ["a", "b", "c"].map((id) => descriptor(id));
  const heights = new Map([
    ["a", 10],
    ["b", 10],
    ["c", 10],
  ]);

  assert.equal(planImageRelocation(descriptors, "a", { heights }), null);
});

test("planImageRelocation no hace nada sin pareja suelta sin imagen", () => {
  assert.equal(planImageRelocation([descriptor("a")], "a"), null);
  assert.equal(
    planImageRelocation([descriptor("a"), descriptor("b", { hasImage: true })], "a"),
    null,
  );
  assert.equal(planImageRelocation([descriptor("a")], "desconocida"), null);
});
