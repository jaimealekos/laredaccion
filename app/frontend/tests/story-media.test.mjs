import test from "node:test";
import assert from "node:assert/strict";

import {
  arrival,
  arrivalBuckets,
  batchLines,
  diffWords,
  facts,
  listHtml,
  mediaGroups,
  sortGroups,
  sourceList,
  storyMediaHtml,
  timeline,
  titleChanges,
} from "../js/story-media.js";

const article = (overrides = {}) => ({
  id: 1,
  source_id: "med",
  source_name: "Medio",
  title: "Titular",
  summary: null,
  url: "https://example.test/1",
  first_seen: "2026-12-22T11:00:00+00:00",
  source_first_seen: "2026-12-22T10:30:00+00:00",
  title_changed: false,
  kind_label: "Noticia",
  author: null,
  position: null,
  ...overrides,
});

test("arrival usa la hora de la pieza y, sin ella, la del medio", () => {
  assert.equal(
    arrival(article({ source_first_seen: "A", first_seen: "B" })),
    "B",
  );
  assert.equal(arrival(article({ source_first_seen: "A", first_seen: null })), "A");
  assert.equal(arrival({}), null);
});

test("titleChanges empareja versiones y omite pares idénticos", () => {
  const articleWithChanges = article({
    title_changed: true,
    title_versions: [
      { title: "Uno", seen_at: "2026-12-22T10:00:00Z" },
      { title: "Uno", seen_at: "2026-12-22T10:05:00Z" },
      { title: "Dos", seen_at: "2026-12-22T10:10:00Z" },
      { title: "Tres", seen_at: "2026-12-22T10:15:00Z" },
    ],
  });
  assert.deepEqual(titleChanges(articleWithChanges), [
    { at: "2026-12-22T10:10:00Z", before: "Uno", after: "Dos" },
    { at: "2026-12-22T10:15:00Z", before: "Dos", after: "Tres" },
  ]);
  assert.deepEqual(titleChanges(article()), []);
  assert.deepEqual(
    titleChanges({ title_changed: true, title_versions: [{ title: "Solo", seen_at: "X" }] }),
    [],
  );
});

test("mediaGroups agrupa por medio en orden de llegada y representa a cada uno con su pieza mejor situada", () => {
  const story = {
    articles: [
      article({
        id: 3,
        source_id: "b",
        source_name: "Beta",
        author: "Ana",
        source_first_seen: "2026-12-22T12:00:00Z",
        first_seen: "2026-12-22T12:00:00Z",
        position: 4,
      }),
      article({
        id: 1,
        source_id: "a",
        source_name: "Alfa",
        author: "Luis",
        source_first_seen: "2026-12-22T10:00:00Z",
        first_seen: "2026-12-22T10:00:00Z",
        position: null,
        title_changed: true,
        title_versions: [
          { title: "Antes", seen_at: "2026-12-22T10:05:00Z" },
          { title: "Ahora", seen_at: "2026-12-22T10:10:00Z" },
        ],
      }),
      article({
        id: 2,
        source_id: "a",
        source_name: "Alfa",
        author: "Luis",
        source_first_seen: "2026-12-22T11:00:00Z",
        first_seen: "2026-12-22T11:00:00Z",
        position: 0,
      }),
    ],
  };

  const groups = mediaGroups(story);
  assert.deepEqual(
    groups.map((group) => group.source),
    ["Alfa", "Beta"],
  );
  assert.equal(groups[0].main.id, 2);
  assert.deepEqual(groups[0].rest.map((item) => item.id), [1]);
  assert.equal(groups[0].position, 0);
  assert.equal(groups[0].author, "Luis");
  assert.equal(groups[0].arrived, "2026-12-22T10:00:00Z");
  assert.equal(groups[0].changes, 1);
  assert.equal(groups[1].position, 4);
  assert.equal(groups[1].rest.length, 0);
});

test("diffWords marca solo la coma al cambiar Hermoso por Hermoso,", () => {
  assert.deepEqual(diffWords("Hermoso", "Hermoso,"), [
    { type: "same", text: "Hermoso" },
    { type: "ins", text: "," },
  ]);
});

test("diffWords pone del antes que ins y conserva la concatenación", () => {
  const before = "El TS confirma la condena";
  const after = "El Supremo confirma la condena";
  const parts = diffWords(before, after);
  const firstDel = parts.findIndex((part) => part.type === "del");
  const firstIns = parts.findIndex((part) => part.type === "ins");
  assert.ok(firstDel >= 0 && firstIns > firstDel);
  assert.equal(
    parts.filter((part) => part.type !== "ins").map((part) => part.text).join(""),
    before,
  );
  assert.equal(
    parts.filter((part) => part.type !== "del").map((part) => part.text).join(""),
    after,
  );
});

test("diffWords funde dos cambios separados solo por espacios", () => {
  assert.deepEqual(diffWords("a b c d", "x y c d"), [
    { type: "del", text: "a b" },
    { type: "ins", text: "x y" },
    { type: "same", text: " c d" },
  ]);
});

test("diffWords devuelve todo del y todo ins si lo común es menos del 40 %", () => {
  const before = "alpha beta gamma delta epsilon";
  const after = "alpha uno dos tres cuatro";
  assert.deepEqual(diffWords(before, after), [
    { type: "del", text: before },
    { type: "ins", text: after },
  ]);
});

test("timeline ordena piezas y cambios y a igual hora pone la pieza primero", () => {
  const story = {
    articles: [
      article({
        id: 1,
        source_name: "Alfa",
        source_first_seen: "2026-12-22T13:00:00Z",
        first_seen: "2026-12-22T13:00:00Z",
        title_changed: true,
        title_versions: [
          { title: "Antes", seen_at: "2026-12-22T12:00:00Z" },
          { title: "Ahora", seen_at: "2026-12-22T13:00:00Z" },
        ],
      }),
      article({
        id: 2,
        source_name: "Beta",
        source_first_seen: "2026-12-22T11:00:00Z",
        first_seen: "2026-12-22T11:00:00Z",
      }),
    ],
  };
  const events = timeline(story);
  assert.deepEqual(
    events.map((event) => [event.type, event.article.id]),
    [
      ["piece", 2],
      ["piece", 1],
      ["change", 1],
    ],
  );
  assert.equal(events[2].before, "Antes");
  assert.equal(events[2].after, "Ahora");
});

test("arrivalBuckets elige 30 minutos, alinea a medianoche de Madrid e incluye huecos", () => {
  // Invierno: medianoche de Madrid = 23:00 UTC del día anterior.
  const articles = [
    article({ source_name: "B", source_first_seen: "2026-12-22T10:05:00Z", first_seen: null }),
    article({ source_name: "A", source_first_seen: "2026-12-22T11:35:00Z", first_seen: null }),
  ];
  const result = arrivalBuckets(articles);
  assert.equal(result.minutes, 30);
  assert.equal(result.bars.length, 4);
  assert.deepEqual(result.bars.map((bar) => bar.count), [1, 0, 0, 1]);
  assert.deepEqual(result.bars[0].batches, [{ clock: "11:05", sources: [{ id: "med", name: "B" }] }]);
  assert.deepEqual(result.bars[3].batches, [{ clock: "12:35", sources: [{ id: "med", name: "A" }] }]);
  assert.equal(result.bars[0].from, "2026-12-22T10:00:00.000Z");
  assert.equal(result.bars[0].to, "2026-12-22T10:30:00.000Z");
});

test("arrivalBuckets separa los medios por hora de llegada y cruza medianoche", () => {
  const articles = [
    article({ source_name: "B", source_first_seen: "2026-12-21T22:35:00Z", first_seen: null }),
    article({ source_name: "B", source_first_seen: "2026-12-21T22:40:00Z", first_seen: null }),
    article({ source_name: "A", source_first_seen: "2026-12-21T22:50:00Z", first_seen: null }),
    article({ source_name: "C", source_first_seen: "2026-12-21T23:20:00Z", first_seen: null }),
  ];
  const result = arrivalBuckets(articles);
  assert.equal(result.minutes, 30);
  assert.equal(result.bars.length, 2);
  assert.deepEqual(
    result.bars[0].batches.map((batch) => [batch.clock, batch.sources.map((source) => source.name)]),
    [["23:35", ["B"]], ["23:40", ["B"]], ["23:50", ["A"]]],
  );
  assert.equal(result.bars[0].count, 3);
  assert.equal(result.bars[0].from, "2026-12-21T22:30:00.000Z");
  assert.equal(result.bars[1].from, "2026-12-21T23:00:00.000Z");
  assert.deepEqual(result.bars[1].batches.map((batch) => batch.clock), ["00:20"]);
});

test("batchLines ordena por alfabeto, con los deportivos detrás", () => {
  const sources = [
    { id: "marca", name: "Marca" },
    { id: "publico", name: "Público" },
    { id: "as", name: "AS" },
    { id: "abc", name: "ABC" },
  ];
  const bar = { batches: [{ clock: "12:38", sources }] };
  assert.deepEqual(batchLines(bar, 30, new Set(["as", "marca"])), [
    { clock: "12:38", sources: "ABC, Público, AS y Marca." },
  ]);
});

test("batchLines junta los medios sin hora ni repetidos si hay muchas horas o la columna es de un día", () => {
  const batch = (clock, name) => ({ clock, sources: [{ id: name, name }] });
  const many = { batches: ["1", "2", "3", "4", "5", "6", "7"].map((n) => batch(n, n < "4" ? "B" : "A")) };
  assert.deepEqual(batchLines(many, 180), [{ clock: "", sources: "A y B." }]);
  assert.deepEqual(batchLines({ batches: [batch("10:00", "A")] }, 1440), [{ clock: "", sources: "A." }]);
});

test("arrivalBuckets devuelve null con menos de dos barras con piezas", () => {
  assert.equal(arrivalBuckets([]), null);
  assert.equal(
    arrivalBuckets([
      article({ source_first_seen: "2026-12-22T10:05:00Z" }),
      article({ source_first_seen: "2026-12-22T10:10:00Z" }),
    ]),
    null,
  );
});

test("arrivalBuckets elige anchuras mayores y múltiplos de un día", () => {
  const dosDias = arrivalBuckets([
    article({ source_name: "A", source_first_seen: "2026-12-20T10:00:00Z", first_seen: null }),
    article({ source_name: "B", source_first_seen: "2026-12-21T18:00:00Z", first_seen: null }),
  ]);
  assert.equal(dosDias.minutes, 120);

  const cuarentaDias = arrivalBuckets([
    article({ source_name: "A", source_first_seen: "2026-11-01T10:00:00Z", first_seen: null }),
    article({ source_name: "B", source_first_seen: "2026-12-11T10:00:00Z", first_seen: null }),
  ]);
  assert.equal(cuarentaDias.minutes, 2880);
  assert.ok(cuarentaDias.bars.length <= 24);
});

test("facts resume cobertura, ausentes, llegada, portada, cambios y piezas", () => {
  const coverage = [
    {
      label: "General",
      present: [
        { source_id: "a", source_name: "Alfa" },
        { source_id: "b", source_name: "Beta" },
      ],
      absent: [{ source_id: "z", source_name: "Zeta" }],
    },
    {
      label: "Otra",
      present: [],
      absent: [
        { source_id: "m", source_name: "Mazo" },
        { source_id: "z", source_name: "Zeta" },
      ],
    },
  ];
  const story = {
    coverage,
    articles: [
      article({
        id: 1,
        source_id: "a",
        source_name: "Alfa",
        source_first_seen: "2026-12-22T10:00:00Z",
        first_seen: null,
        position: 3,
      }),
      article({
        id: 2,
        source_id: "b",
        source_name: "Beta",
        source_first_seen: "2026-12-22T11:00:00Z",
        first_seen: null,
        position: 0,
        title_changed: true,
        title_versions: [
          { title: "Uno", seen_at: "2026-12-22T11:05:00Z" },
          { title: "Dos", seen_at: "2026-12-22T11:10:00Z" },
        ],
      }),
    ],
  };
  const data = facts(story);
  assert.equal(data.present, 2);
  assert.equal(data.total, 4);
  assert.deepEqual(data.absent, ["Mazo", "Zeta"]);
  assert.deepEqual(data.first, { source: "Alfa", at: "2026-12-22T10:00:00Z" });
  assert.deepEqual(data.opens, ["Beta"]);
  assert.deepEqual(data.best, { source: "Beta", position: 0 });
  assert.equal(data.changed, 1);
  assert.equal(data.pieces, 2);
});

test("facts sin coverage calcula presentes con articles y total null", () => {
  const story = {
    articles: [
      article({ source_id: "a", source_name: "Alfa", position: null }),
      article({ id: 2, source_id: "b", source_name: "Beta", position: null }),
      article({ id: 3, source_id: "a", source_name: "Alfa", position: null }),
    ],
  };
  const data = facts(story);
  assert.equal(data.present, 2);
  assert.equal(data.total, null);
  assert.deepEqual(data.absent, []);
  assert.deepEqual(data.opens, []);
  assert.equal(data.best, null);
  assert.equal(data.pieces, 3);
});

test("sortGroups no muta y ordena por portada o por medio", () => {
  const groups = [
    { source: "Zeta", position: null, arrived: "2026-12-22T10:00:00Z" },
    { source: "Alfa", position: 2, arrived: "2026-12-22T12:00:00Z" },
    { source: "Beta", position: 0, arrived: "2026-12-22T13:00:00Z" },
    { source: "Alfa 2", position: 2, arrived: "2026-12-22T11:00:00Z" },
  ];
  const original = groups.map((group) => group.source);
  assert.deepEqual(
    sortGroups(groups, "portada").map((group) => group.source),
    ["Beta", "Alfa 2", "Alfa", "Zeta"],
  );
  assert.deepEqual(
    sortGroups(groups, "medio").map((group) => group.source),
    ["Alfa", "Alfa 2", "Beta", "Zeta"],
  );
  assert.deepEqual(groups.map((group) => group.source), original);
});

test("sourceList usa coma, y, y la conjunción e ante sonido i", () => {
  assert.equal(sourceList([]), "");
  assert.equal(sourceList(["A"]), "A");
  assert.equal(sourceList(["A", "B"]), "A y B");
  assert.equal(sourceList(["A", "B", "C"]), "A, B y C");
  assert.equal(sourceList(["A", "Infobae"]), "A e Infobae");
  assert.equal(sourceList(["A", "infoLibre"]), "A e infoLibre");
  assert.equal(sourceList(["A", "Hielo"]), "A y Hielo");
  assert.equal(sourceList(["A", "B", "Infobae"]), "A, B e Infobae");
});

test("storyMediaHtml devuelve cadena vacía sin artículos", () => {
  assert.equal(storyMediaHtml({ articles: [] }), "");
  assert.equal(storyMediaHtml({}), "");
});

const fullStory = {
  lead: { entities: ["Rubiales"] },
  coverage: [
    {
      label: "General",
      present: [
        { source_id: "a", source_name: "Alfa" },
        { source_id: "b", source_name: "Beta" },
      ],
      absent: [{ source_id: "z", source_name: "Zeta" }],
    },
  ],
  articles: [
    article({
      id: 1,
      source_id: "a",
      source_name: "Alfa",
      title: "Beso, consentido en Madrid",
      summary: "Resumen principal",
      author: "Ana Pérez",
      kind_label: "Última hora",
      position: 0,
      source_first_seen: "2026-12-22T11:00:00Z",
      first_seen: null,
      title_changed: true,
      title_versions: [
        { title: "Beso, consentido en Madrid", seen_at: "2026-12-22T11:02:00Z" },
        { title: "Beso, consentido en Madrid hoy", seen_at: "2026-12-22T11:05:00Z" },
      ],
    }),
    article({
      id: 2,
      source_id: "a",
      source_name: "Alfa",
      title: "Beso, consentido en Madrid: segunda pieza",
      author: "Redacción",
      kind_label: "Noticia",
      position: 2,
      source_first_seen: "2026-12-22T11:20:00Z",
      first_seen: null,
    }),
    article({
      id: 3,
      source_id: "b",
      source_name: "Beta",
      title: "Beso, consentido en Granada",
      author: "Beta",
      kind_label: "Deportes",
      position: 2,
      source_first_seen: "2026-12-22T11:40:00Z",
      first_seen: null,
    }),
  ],
};

test("storyMediaHtml arma la sección completa con marcado accesible", () => {
  const html = storyMediaHtml(fullStory);
  assert.match(html, /<section class="sm" aria-labelledby="sm-title">/);
  assert.match(html, /<h2 id="sm-title" class="visually-hidden">Titulares por medio<\/h2>/);
  assert.match(html, /<dt>La dan<\/dt><dd><b>2<\/b> de 3 medios<\/dd>/);
  assert.match(html, /<dt>Primera en llegar<\/dt>/);
  assert.match(html, /<dt>Abre portada<\/dt><dd><b class="sm-name">Alfa<\/b><\/dd>/);
  assert.match(html, /<dt>Titulares cambiados<\/dt><dd><b>1<\/b> de 3<\/dd>/);
  assert.match(html, /<b>No la dan:<\/b> Zeta\./);
  assert.match(html, /data-sort="portada" aria-pressed="true"/);
  assert.match(html, /data-sort="hora" aria-pressed="false"/);
  assert.match(html, /data-sort="medio" aria-pressed="false"/);
  assert.match(html, /Solo titulares cambiados/);
  assert.match(html, /<div class="sm-list" aria-live="off">/);
  assert.match(html, /<h3 id="sm-words-title">Las palabras del titular<\/h3>/);
  assert.match(html, /«beso»/);
  assert.match(html, /<span class="sm-word-n">2 de 2<\/span>/);
  assert.match(html, /<p>Alfa y Beta<\/p>/);
});

test("storyMediaHtml muestra cambios del principal fuera y del resto dentro del desplegable", () => {
  const html = listHtml(fullStory, "portada", false);
  assert.match(html, /<span class="sm-lead"><b class="sm-open">Abre<\/b><\/span>/);
  assert.match(html, /<span class="sm-author">Ana Pérez<\/span>/);
  assert.match(html, /<span class="sm-tag">Última hora<\/span>/);
  assert.equal(html.includes('<span class="sm-author">Redacción</span>'), false);
  assert.equal(html.includes('<span class="sm-author">Beta</span>'), false);
  assert.equal(html.includes('<span class="sm-tag">Noticia</span>'), false);
  assert.equal(html.includes('<span class="sm-tag">Deportes</span>'), false);
  assert.match(html, /<details class="sm-more"><summary>Entradilla y 1 pieza más<\/summary>/);
  assert.match(html, /<p class="sm-sum">Resumen principal<\/p>/);
  assert.match(html, /<li class="sm-row"><span class="sm-lead"><b>3\.º<\/b><\/span>/);
  const mainRowEnd = html.indexOf("<details");
  const mainChange = html.indexOf('<div class="sm-change">');
  assert.ok(mainChange > 0 && mainChange < mainRowEnd);
  assert.match(html, /Beso, consentido en Madrid <ins>hoy<\/ins>/);
});

test("listHtml en hora pinta gráfica, eje, días y hora repetida oculta", () => {
  const story = {
    articles: [
      article({
        id: 1,
        source_name: "Alfa",
        position: 0,
        source_first_seen: "2026-12-21T22:50:00Z",
        first_seen: null,
        title: "Uno",
      }),
      article({
        id: 2,
        source_name: "Beta",
        position: 4,
        source_first_seen: "2026-12-21T22:50:00Z",
        first_seen: null,
        title: "Dos",
      }),
      article({
        id: 3,
        source_name: "Beta",
        position: 4,
        source_first_seen: "2026-12-21T23:20:00Z",
        first_seen: null,
        title: "Tres",
      }),
    ],
  };
  const html = listHtml(story, "hora", false);
  assert.match(html, /<figcaption>Piezas llegadas cada media hora<\/figcaption>/);
  assert.match(html, /class="sm-col" aria-describedby="sm-tip"/);
  assert.match(html, /data-range="21 dic, 23:30 – 00:00"/);
  assert.match(html, /data-count="2 piezas"/);
  assert.match(html, /data-lines="\[\{&quot;clock&quot;:&quot;23:50&quot;,&quot;sources&quot;:&quot;Alfa y Beta\.&quot;\}\]"/);
  assert.match(html, /aria-label="21 dic, 23:30 – 00:00, 2 piezas\. 23:50: Alfa y Beta\."/);
  assert.match(html, /<span style="height:100%"><\/span>/);
  assert.match(html, /<div class="sm-axis" aria-hidden="true">/);
  assert.match(html, /22 dic/);
  assert.match(html, /<li class="sm-day">Lunes, 21 de diciembre<\/li>/);
  assert.match(html, /<li class="sm-day">Martes, 22 de diciembre<\/li>/);
  assert.match(html, /<span class="sm-side">Abre portada<\/span>/);
  assert.match(html, /<span class="sm-side">5\.º en portada<\/span>/);
  assert.match(
    html,
    /<time class="sm-lead"><span class="visually-hidden">23:50<\/span><\/time>/,
  );
});

test("solo titulares cambiados filtra filas y en hora quita la gráfica", () => {
  const story = {
    articles: [
      article({
        id: 1,
        source_id: "a",
        source_name: "Alfa",
        source_first_seen: "2026-12-22T10:00:00Z",
        first_seen: null,
      }),
      article({
        id: 2,
        source_id: "b",
        source_name: "Beta",
        source_first_seen: "2026-12-22T11:00:00Z",
        first_seen: null,
        title_changed: true,
        title_versions: [
          { title: "Antes", seen_at: "2026-12-22T11:02:00Z" },
          { title: "Después", seen_at: "2026-12-22T11:05:00Z" },
        ],
      }),
    ],
  };
  const portada = listHtml(story, "portada", true);
  assert.match(portada, /<b>Beta<\/b>/);
  assert.equal(portada.includes("<b>Alfa</b>"), false);
  const hora = listHtml(story, "hora", true);
  assert.equal(hora.includes("sm-chart"), false);
  assert.match(hora, /sm-row-change/);
  assert.match(hora, /Antes/);
  assert.equal(hora.includes('class="sm-row"'), false);
  const words = storyMediaHtml(story);
  assert.match(words, /Solo titulares cambiados/);
});

test("el resumen del desplegable cubre Entradilla, 1 y 2 piezas más", () => {
  const base = {
    articles: [
      article({ id: 1, source_id: "a", source_name: "Alfa", summary: "Suma" }),
      article({ id: 2, source_id: "a", source_name: "Alfa", first_seen: "2026-12-22T11:01:00+00:00" }),
    ],
  };
  assert.match(listHtml(base, "portada", false), /<summary>Entradilla y 1 pieza más<\/summary>/);
  base.articles[0].summary = null;
  assert.match(listHtml(base, "portada", false), /<summary>1 pieza más<\/summary>/);
  base.articles.push(
    article({ id: 3, source_id: "a", source_name: "Alfa", first_seen: "2026-12-22T11:02:00+00:00" }),
  );
  assert.match(listHtml(base, "portada", false), /<summary>2 piezas más<\/summary>/);
  base.articles[0].summary = "Suma";
  assert.match(listHtml(base, "portada", false), /<summary>Entradilla y 2 piezas más<\/summary>/);
  const noDetails = {
    articles: [article({ id: 1 })],
  };
  assert.equal(listHtml(noDetails, "portada", false).includes("<details"), false);
  const onlySummary = { articles: [article({ id: 1, summary: "Solo esto" })] };
  assert.match(listHtml(onlySummary, "portada", false), /<summary>Entradilla<\/summary>/);
});

test("escapa HTML de los datos y sanea URLs que no son http(s)", () => {
  const story = {
    articles: [
      article({
        id: 1,
        source_id: "a",
        source_name: "<b>Medio</b>",
        title: "<script>alert(1)</script> & \"comillas\"",
        summary: "<img src=x>",
        author: "<i>Autor</i>",
        kind_label: "<u>Etiqueta</u>",
        url: "javascript:alert(1)",
      }),
    ],
  };
  const html = storyMediaHtml(story);
  assert.equal(html.includes("<script>"), false);
  assert.equal(html.includes("<img src=x>"), false);
  assert.equal(html.includes("<b>Medio</b>"), false);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt; &amp; &quot;comillas&quot;/);
  assert.match(html, /href="#"/);
  const safe = listHtml(
    { articles: [article({ id: 1, url: "https://example.test/a?x=1&y=2" })] },
    "portada",
    false,
  );
  assert.match(safe, /href="https:\/\/example\.test\/a\?x=1&amp;y=2"/);
});

test("historia de un solo medio y sin coverage no muestra lo que no toca", () => {
  const story = {
    articles: [
      article({
        id: 1,
        source_id: "solo",
        source_name: "Solo",
        summary: null,
        position: null,
        author: null,
        source_first_seen: null,
        first_seen: null,
        kind_label: "Noticia",
      }),
    ],
  };
  const html = storyMediaHtml(story);
  assert.match(html, /<dt>La dan<\/dt><dd><b>1<\/b> medio<\/dd>/);
  assert.equal(html.includes("de null"), false);
  assert.equal(html.includes("Primera en llegar"), false);
  assert.equal(html.includes("Abre portada"), false);
  assert.equal(html.includes("Mejor puesto"), false);
  assert.equal(html.includes("Titulares cambiados"), false);
  assert.equal(html.includes("sm-only"), false);
  assert.equal(html.includes("No la dan"), false);
  assert.equal(html.includes("sm-words"), false);
  assert.match(html, /—<\/span><span class="visually-hidden">Sin puesto en portada<\/span>/);
  assert.equal(html.includes('class="sm-author"'), false);
  assert.equal(html.includes("<time"), false);
});

test("muestra Mejor puesto cuando nadie abre portada y los nombra si abren varios", () => {
  const mejor = storyMediaHtml({
    articles: [
      article({
        id: 1,
        source_id: "a",
        source_name: "El País",
        position: 3,
        source_first_seen: "2026-12-22T10:00:00Z",
      }),
    ],
  });
  assert.match(mejor, /<dt>Mejor puesto<\/dt><dd><b>4\.º<\/b> El País<\/dd>/);

  const varias = storyMediaHtml({
    articles: [
      article({ id: 1, source_id: "a", source_name: "Alfa", position: 0 }),
      article({
        id: 2,
        source_id: "b",
        source_name: "Beta",
        position: 0,
        first_seen: "2026-12-22T11:00:00+00:00",
      }),
    ],
  });
  assert.match(
    varias,
    /<dt>Abre portada<\/dt><dd><b>2<\/b> medios: Alfa y Beta<\/dd>/,
  );
});

test("la primera llegada lleva día si no es de hoy", () => {
  const html = storyMediaHtml({
    articles: [
      article({
        id: 1,
        source_name: "Alfa",
        source_first_seen: "2020-01-02T11:27:00Z",
        first_seen: null,
      }),
    ],
  });
  assert.match(html, /<dt>Primera en llegar<\/dt><dd><b>2 ene, 12:27<\/b> Alfa<\/dd>/);
});

test("las palabras del titular solo salen con dos palabras o más", () => {
  const una = storyMediaHtml({
    articles: [
      article({ id: 1, source_id: "a", source_name: "A", title: "Terremoto" }),
      article({ id: 2, source_id: "b", source_name: "B", title: "Terremoto" }),
    ],
  });
  assert.equal(una.includes("sm-words"), false);
  const dos = storyMediaHtml({
    articles: [
      article({ id: 1, source_id: "a", source_name: "A", title: "Beso, consentido" }),
      article({ id: 2, source_id: "b", source_name: "B", title: "Beso, consentido" }),
    ],
  });
  assert.match(dos, /<aside class="sm-words"/);
  assert.match(dos, /«beso»/);
  assert.match(dos, /«consentido»/);
});

test("app.js integra storyMediaHtml y bindStoryMedia sin el código viejo", async () => {
  const { readFileSync } = await import("node:fs");
  const source = readFileSync(
    new URL("../js/app.js", import.meta.url),
    "utf8",
  );
  assert.match(source, /<h1>|<h1>|\$\{storyMediaHtml\(story\)\}/);
  assert.match(source, /bindStoryMedia\(mediaSection, story\)/);
  assert.match(source, /function bindStoryMedia\(section, story\)/);
  assert.match(source, /listHtml\(story, sortKey, onlyChanged, sportsIds\)/);
  assert.match(source, /column\.dataset\.range/);
  assert.ok(source.includes("tip.style.left = `${left}px`"));
  for (const old of [
    "explanationRows",
    "coverageSection",
    "titleHistory",
    "positionLabel",
    "signedNumber",
    "absentOnlyLabels",
    "coverageTip",
    "explanationLabel",
    "coverageHeadlines",
    "isCoverageLabel",
    "explanationText",
    "setupPinTips",
    "why-wrap",
  ]) {
    assert.equal(source.includes(old), false, `app.js conserva ${old}`);
  }
});

test("index.html enlaza ficha.css tras hemeroteca.css y la limpieza CSS quitó el bloque viejo", async () => {
  const { readFileSync } = await import("node:fs");
  const html = readFileSync(
    new URL("../index.html", import.meta.url),
    "utf8",
  );
  const hemeroteca = html.indexOf('href="css/hemeroteca.css"');
  const ficha = html.indexOf('href="css/ficha.css"');
  assert.ok(hemeroteca >= 0 && ficha > hemeroteca);
  const appCss = readFileSync(
    new URL("../css/app.css", import.meta.url),
    "utf8",
  );
  for (const selector of [
    ".why-wrap",
    ".why-cover",
    ".why-tip",
    ".explanation",
    ".headlines",
    ".headline-",
    ".source-position",
    ".opening-source",
    ".coverage-",
    ".title-history",
  ]) {
    assert.equal(appCss.includes(selector), false, `app.css conserva ${selector}`);
  }
  const hemerotecaCss = readFileSync(
    new URL("../css/hemeroteca.css", import.meta.url),
    "utf8",
  );
  for (const selector of [".why-tip", ".headline-link", ".headlines li"]) {
    assert.equal(
      hemerotecaCss.includes(selector),
      false,
      `hemeroteca.css conserva ${selector}`,
    );
  }
});

test("las barras de un día o más dan fechas, no horas", () => {
  const story = {
    articles: [
      article({ id: 1, source_name: "A", first_seen: "2026-12-01T10:00:00Z" }),
      article({ id: 2, source_name: "B", first_seen: "2026-12-15T10:00:00Z" }),
    ],
  };
  assert.match(listHtml(story, "hora"), /data-range="1 dic"/);
});

test("la cronología pliega lo que pasa de 40 filas", () => {
  const many = (count) => ({
    articles: Array.from({ length: count }, (_, index) =>
      article({ id: index, source_id: `m${index}`, source_name: `M${index}` }),
    ),
  });
  assert.equal(listHtml(many(40), "hora").includes("sm-later"), false);
  const html = listHtml(many(41), "hora");
  assert.equal(html.split('<li class="sm-row">').length - 1, 41);
  assert.equal(html.split("sm-later")[1].split('<li class="sm-row">').length - 1, 1);
});

test("con el filtro, el desplegable que guarda el cambio sale abierto", () => {
  const story = {
    articles: [
      article({ id: 1, position: 1 }),
      article({
        id: 2,
        title_changed: true,
        title_versions: [
          { title: "Antes", seen_at: "2026-12-22T11:02:00Z" },
          { title: "Después", seen_at: "2026-12-22T11:05:00Z" },
        ],
      }),
    ],
  };
  assert.match(listHtml(story, "portada", true), /<details class="sm-more" open>/);
  assert.match(listHtml(story, "portada", false), /<details class="sm-more">/);
});

test("con una sola pieza no hay pestañas", () => {
  assert.equal(storyMediaHtml({ articles: [article()] }).includes("sm-bar"), false);
});
