import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  discussionHtml,
  cartoonsHtml,
  looseHtml,
  opinionAdminHtml,
  opinionHtml,
  topicPanelHtml,
  topicRailHtml,
  viewerDismiss,
  wireOpinion,
} from "../js/opinion.js";

const column = (overrides = {}) => ({
  id: "a1",
  title: "Titular de la columna",
  author: "Ana Pérez",
  source_id: "s1",
  source_name: "Diario Uno",
  summary: "Entradilla de la columna.",
  image: "https://img.test/1.jpg",
  url: "https://diario.test/1",
  first_seen: "2026-12-23T08:00:00Z",
  stance: "yes",
  ...overrides,
});

const topic = (overrides = {}) => ({
  id: 1,
  name: "El tema",
  question: "¿Está claro el tema?",
  debate: true,
  yes_label: "A favor",
  no_label: "En contra",
  n_columns: 3,
  n_sources: 2,
  columns: [
    column({ id: "a1", stance: "yes", source_id: "s1", source_name: "Uno" }),
    column({ id: "a2", stance: "unclear", source_id: "s2", source_name: "Dos" }),
    column({ id: "a3", stance: "no", source_id: "s1", source_name: "Uno" }),
  ],
  ...overrides,
});

const page = (overrides = {}) => ({
  updated_at: "2026-12-23T09:00:00Z",
  n_columns: 3,
  n_sources: 2,
  topics: [],
  cartoons: [],
  loose: [],
  ...overrides,
});

function cssRule(css, selector) {
  const source = css.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const match of source.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selectors = match[1].split(",").map((part) => part.trim());
    if (selectors.includes(selector)) return match[2];
  }
  return "";
}

test("la página sigue el orden aprobado y abre el primer tema", () => {
  const html = opinionHtml({
    items: [],
    page: page({
      topics: [
        topic({ id: 1, name: "Primero", question: "¿Primera pregunta?" }),
        topic({ id: 2, name: "Segundo", question: "¿Segunda pregunta?" }),
      ],
      cartoons: [column({ title: "Viñeta", author: "Dibujante", full_image: "https://img.test/full.jpg" })],
      loose: [column({ title: "Suelta", author: null })],
    }),
  });
  const order = [
    "<h1>Opinión</h1>",
    'class="opinion-topics"',
    'class="opinion-stage"',
    '<h2 id="opinion-cartoons-title">Viñetas</h2>',
    '<h2 id="opinion-next-title">También se discute</h2>',
    '<h2 id="opinion-loose-title">Por libre</h2>',
    "<summary>Cómo se ordena esta página</summary>",
  ];
  let previous = -1;
  for (const needle of order) {
    const position = html.indexOf(needle);
    assert.ok(position > previous, `falta o está desordenado: ${needle}`);
    previous = position;
  }
  assert.match(html, /Primero <span>3<\/span>/);
  assert.match(html, /aria-pressed="true"[^>]*>Primero/);
  assert.match(html, /aria-pressed="false"[^>]*>Segundo/);
  assert.match(html, /¿Primera pregunta\?/);
  assert.match(html, /También se discute[\s\S]*¿Segunda pregunta\?/);
  assert.match(html, /La postura de cada columna la deduce una IA del titular y la entradilla/);
  assert.equal(html.includes("Lo que dicen los periódicos"), false);
});

test("los temas van en píldoras que envuelven, sin desplazamiento horizontal", () => {
  const topics = Array.from({ length: 8 }, (_, index) =>
    topic({ id: index + 1, name: `Tema número ${index + 1} con nombre largo` }),
  );
  const html = topicRailHtml(topics);
  assert.equal((html.match(/class="opinion-topic"/g) ?? []).length, 8);
  assert.equal((html.match(/aria-pressed="true"/g) ?? []).length, 1);
  const css = readFileSync(new URL("../css/opinion.css", import.meta.url), "utf8");
  const rule = cssRule(css, ".opinion-topics");
  assert.match(rule, /display:\s*flex/);
  assert.match(rule, /flex-wrap:\s*wrap/);
  assert.equal(/overflow-x\s*:/.test(rule), false);
  assert.equal(/overflow-x\s*:\s*(auto|scroll)/.test(css), false);
});

test("el tema con barra pinta conteo, pregunta, rayas, etiquetas y listas de 4 con Ver N más", () => {
  const columns = [
    ...Array.from({ length: 6 }, (_, i) =>
      column({ id: `y${i}`, stance: "yes", author: `Firma ${i}`, source_name: `Medio ${i % 3}`, source_id: `s${i % 3}` }),
    ),
    column({ id: "u1", stance: "unclear", author: "Matiz", source_id: "s4", source_name: "Cuarto" }),
    column({ id: "n1", stance: "no", author: "Contra", source_id: "s5", source_name: "Quinto" }),
    column({ id: "n2", stance: "no", author: "Otra", source_id: "s6", source_name: "Sexto" }),
  ];
  const html = topicPanelHtml(
    topic({
      n_columns: 9,
      n_sources: 6,
      yes_label: "Sí, había que hacerlo",
      no_label: "No, era un error",
      columns,
    }),
  );
  assert.match(html, /9 columnas de 6 medios/);
  assert.match(html, /<h2 class="opinion-topic-title" tabindex="-1">¿Está claro el tema\?<\/h2>/);
  assert.equal((html.match(/class="opinion-mark"/g) ?? []).length, columns.length);
  assert.match(html, /data-signature="Firma 0" data-title="Titular de la columna"/);
  assert.match(html, /class="opinion-tally-note"/);
  assert.match(html, /Sí, había que hacerlo/);
  assert.match(html, /Con matices/);
  assert.match(html, /No, era un error/);
  assert.match(html, /Ver 2 más/);
  assert.equal((html.match(/<li class="opinion-piece[^"]*" hidden>/g) ?? []).length, 2);
});

test("un tema sin barra usa el nombre como titular y destaca la columna con foto", () => {
  const html = topicPanelHtml(
    topic({
      debate: false,
      question: null,
      name: "Tema sin barra",
      columns: [
        column({ id: "a", title: "Sin foto", image: null, summary: "Resumen" }),
        column({ id: "b", title: "Con foto", image: "https://img.test/b.jpg", summary: "Su entradilla" }),
        column({ id: "c", title: "Otra más", image: "https://img.test/c.jpg" }),
      ],
    }),
  );
  assert.match(html, /<h2 class="opinion-topic-title" tabindex="-1">Tema sin barra<\/h2>/);
  assert.equal(html.includes("opinion-tally"), false);
  assert.equal((html.match(/class="opinion-mark"/g) ?? []).length, 0);
  assert.match(html, /<article class="opinion-first">[\s\S]*https:\/\/img\.test\/b\.jpg[\s\S]*Su entradilla/);
  assert.match(html, /Otra más/);
});

test("enlaces a medios en pestaña nueva, rel noopener noreferrer e imágenes sin referrer", () => {
  const html = opinionHtml({
    items: [],
    page: page({
      topics: [topic()],
      cartoons: [column({ author: "Dibujante", image: "https://img.test/toon.jpg", full_image: "https://img.test/full.jpg" })],
      loose: [column({ author: null })],
    }),
  });
  const links = html.match(/<a [^>]*href="https:\/\/diario\.test\/[^"]*"[^>]*>/g) ?? [];
  assert.ok(links.length >= 4);
  for (const link of links) {
    assert.match(link, /target="_blank"/);
    assert.match(link, /rel="noopener noreferrer"/);
  }
  const images = html.match(/<img [^>]*>/g) ?? [];
  assert.ok(images.length >= 1);
  for (const image of images) {
    assert.match(image, /referrerpolicy="no-referrer"/);
  }
  assert.match(html, /aria-label="Ampliar viñeta: Titular de la columna"/);
  assert.match(html, /class="[^"]*opinion-toon-ph"/);
});

test("todo texto de medios y de la IA sale escapado", () => {
  const evil = `"><script>alert(1)</script><b>x</b>&`;
  const html = opinionHtml({
    items: [{ id: 1, title: evil, author: evil, source_name: evil, summary: evil, url: `https://x.test/?a=${evil}`, image: `https://img.test/${evil}` }],
    page: page({
      topics: [
        topic({
          name: evil,
          question: evil,
          yes_label: evil,
          no_label: evil,
          columns: [column({ title: evil, author: evil, source_name: evil, summary: evil, url: `https://x.test/?a=${evil}`, image: `https://img.test/${evil}` })],
        }),
      ],
      cartoons: [column({ title: evil, author: evil, source_name: evil, url: `https://x.test/?a=${evil}`, image: `https://img.test/${evil}`, full_image: `https://img.test/${evil}` })],
      loose: [column({ title: evil, author: evil, source_name: evil, url: `https://x.test/?a=${evil}` })],
    }),
  });
  assert.equal(html.includes("<script>alert(1)</script>"), false);
  assert.equal(html.includes("<b>x</b>"), false);
  assert.equal(html.includes('"><script>'), false);
  assert.ok(html.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
  assert.ok(html.includes("&quot;&gt;&lt;script&gt;"));
});

test("sin page o con page vacía se muestra la lista de hoy con items", () => {
  const items = [column({ title: "Columna de hoy", author: "Firma", source_name: "Medio", summary: "Resumen" })];
  for (const data of [{ items }, { items, page: null }, { items, page: page() }]) {
    const html = opinionHtml(data);
    assert.match(html, /class="opinion-legacy"/);
    assert.match(html, /Columna de hoy/);
    assert.match(html, /Firma/);
    assert.equal(html.includes('class="opinion-topics"'), false);
  }
  assert.match(opinionHtml({ items: [] }), /Todavía no hay artículos de opinión\./);
});

test("viñetas, temas siguientes y por libre se pintan con su texto", () => {
  const topics = [topic({ id: 1 }), topic({ id: 2, question: "¿Otra pregunta?" }), topic({ id: 3, question: "¿Tercera?" }), topic({ id: 4, question: "¿Cuarta?" })];
  const cartoons = cartoonsHtml([column({ title: "Viñeta 1", author: "Dibujante", image: "https://img.test/t.jpg" })]);
  assert.match(cartoons, /Viñeta 1/);
  assert.match(cartoons, /Dibujante/);
  const discussion = discussionHtml(topics, 1);
  assert.equal((discussion.match(/data-open-topic=/g) ?? []).length, 3);
  assert.equal(discussion.includes("¿Otra pregunta?") && discussion.includes("¿Tercera?") && discussion.includes("¿Cuarta?"), true);
  assert.equal(discussion.includes("¿Está claro el tema?"), false);
  const loose = looseHtml([column({ title: "Suelta", author: "Alguien", source_name: "Medio" })]);
  assert.match(loose, /Suelta/);
  assert.match(loose, /Alguien/);
});

test("con 60 columnas y 8 temas el HTML y el CSS no desbordan a 360 px", () => {
  const columns = Array.from({ length: 60 }, (_, index) =>
    column({
      id: `c${index}`,
      title: `Columna ${index}`,
      stance: index % 3 === 0 ? "yes" : index % 3 === 1 ? "unclear" : "no",
      source_id: `s${index % 7}`,
      source_name: `Medio ${index % 7}`,
    }),
  );
  const topics = Array.from({ length: 8 }, (_, index) =>
    topic({
      id: index + 1,
      name: `Tema ${index + 1}`,
      question: `¿Pregunta ${index + 1}?`,
      n_columns: index === 0 ? 60 : 3,
      columns: index === 0 ? columns : topic().columns,
    }),
  );
  const html = opinionHtml({ items: [], page: page({ topics }) });
  assert.equal((html.match(/class="opinion-topics"/g) ?? []).length, 1);
  assert.equal((html.match(/class="opinion-topic"/g) ?? []).length, 8);
  assert.equal((html.match(/class="opinion-mark"/g) ?? []).length, 60);
  const css = readFileSync(new URL("../css/opinion.css", import.meta.url), "utf8");
  assert.match(cssRule(css, ".opinion-marks"), /min-width:\s*0/);
  assert.match(cssRule(css, ".opinion-group"), /min-width:\s*0/);
  const markRule = cssRule(css, ".opinion-mark");
  assert.match(markRule, /flex:\s*1 1 0/);
  assert.match(markRule, /min-width:\s*0/);
  assert.match(cssRule(css, ".opinion-sides > *"), /min-width:\s*0/);
  assert.match(cssRule(css, ".opinion-stage"), /min-width:\s*0/);
  assert.equal(/overflow-x\s*:\s*(auto|scroll)/.test(css), false);
});

test("colores de postura con variante oscura y siempre con texto", () => {
  const css = readFileSync(new URL("../css/opinion.css", import.meta.url), "utf8");
  for (const value of ["#1B6A74", "#6B665E", "#96500A", "#6FC3CD", "#A8A399", "#EBA65C"]) {
    assert.ok(css.includes(value), `falta el color ${value}`);
  }
  assert.match(css, /prefers-color-scheme:\s*dark/);
  const html = topicPanelHtml(topic());
  assert.match(html, /A favor/);
  assert.match(html, /Con matices/);
  assert.match(html, /En contra/);
});

test("admin: cada tema con pregunta lleva interruptor y selector de postura", () => {
  const html = opinionAdminHtml([
    {
      id: 7,
      name: "Tema <b>",
      question: "¿Pregunta?",
      hidden: false,
      columns: [
        { id: "a1", title: "Titular <script>", author: null, source_name: "Medio &", url: "https://x.test", stance: "yes", manual: 0 },
        { id: "a2", title: "Otra", author: "Ana", source_name: "Medio", url: "https://x.test/2", stance: "unclear", manual: 1 },
      ],
    },
  ]);
  assert.match(html, /Mostrar la barra/);
  assert.match(html, /data-opinion-visible checked/);
  assert.equal((html.match(/data-opinion-stance/g) ?? []).length, 2);
  assert.match(html, /<option value="yes" selected>A favor<\/option>/);
  assert.match(html, /<option value="unclear" selected>Con matices<\/option>/);
  assert.match(html, /<option value="no">En contra<\/option>/);
  assert.match(html, /Tema &lt;b&gt;/);
  assert.match(html, /Titular &lt;script&gt;/);
  assert.equal(html.includes("<script>"), false);
});

test("visor: abre con showModal, bloquea el fondo y cierra por imagen, fondo, Escape o enlace", () => {
  const classes = new Set();
  const doc = {
    documentElement: {
      classList: {
        add: (...names) => names.forEach((name) => classes.add(name)),
        remove: (...names) => names.forEach((name) => classes.delete(name)),
        contains: (name) => classes.has(name),
      },
    },
    defaultView: { matchMedia: () => ({ matches: false }) },
  };
  const listeners = new Map();
  const image = {
    src: "",
    alt: "",
    hidden: false,
    events: new Map(),
    addEventListener(type, handler) {
      if (!this.events.has(type)) this.events.set(type, []);
      this.events.get(type).push(handler);
    },
    fire(type) {
      for (const handler of this.events.get(type) ?? []) handler({});
    },
    closest(selector) {
      return selector === ".opinion-viewer" ? {} : null;
    },
  };
  const nodes = {
    ".opinion-viewer-image": image,
    ".opinion-viewer-title": { textContent: "" },
    ".opinion-viewer-author": { textContent: "", hidden: false },
    ".opinion-viewer-source": { textContent: "", hidden: false },
    ".opinion-viewer-link": { textContent: "", href: "" },
  };
  const dialog = {
    open: false,
    dataset: {},
    addEventListener(type, handler) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(handler);
    },
    fire(type, event = {}) {
      for (const handler of listeners.get(type) ?? []) handler(event);
    },
    showModal() {
      this.open = true;
    },
    close() {
      if (!this.open) return;
      this.open = false;
      this.fire("close", {});
    },
    querySelector(selector) {
      return nodes[selector] ?? null;
    },
    closest() {
      return null;
    },
    contains() {
      return true;
    },
  };
  const rootListeners = new Map();
  const root = {
    ownerDocument: doc,
    addEventListener(type, handler) {
      if (!rootListeners.has(type)) rootListeners.set(type, []);
      rootListeners.get(type).push(handler);
    },
    fire(type, event = {}) {
      for (const handler of rootListeners.get(type) ?? []) handler(event);
    },
    querySelector(selector) {
      return selector === ".opinion-viewer" ? dialog : null;
    },
    querySelectorAll() {
      return [];
    },
    contains() {
      return true;
    },
  };
  let focused = 0;
  const toon = {
    dataset: { cartoon: "0" },
    classList: { contains: (name) => name === "opinion-toon-button" },
    focus() {
      focused += 1;
    },
    closest(selector) {
      if (selector === ".opinion-toon-button") return toon;
      return null;
    },
  };
  const cartoon = {
    title: "Viñeta grande",
    author: "Marta",
    source_name: "Diario",
    image: "https://img.test/thumb.jpg",
    full_image: "https://img.test/full.jpg",
    url: "https://diario.test/vineta",
  };
  const data = { topics: [], cartoons: [cartoon], loose: [] };
  wireOpinion(root, data);

  root.fire("click", { target: toon });
  assert.equal(dialog.open, true);
  assert.equal(image.src, "https://img.test/full.jpg");
  assert.equal(image.alt, "Viñeta grande");
  assert.equal(nodes[".opinion-viewer-author"].textContent, "Marta");
  assert.equal(nodes[".opinion-viewer-source"].textContent, "Diario");
  assert.equal(nodes[".opinion-viewer-link"].textContent, "Ver en Diario");
  assert.equal(nodes[".opinion-viewer-link"].href, "https://diario.test/vineta");

  const anchor = { closest: (selector) => (selector === "a" ? {} : null) };
  dialog.fire("click", { target: anchor });
  assert.equal(dialog.open, true);

  dialog.fire("click", { target: dialog });
  assert.equal(dialog.open, false);
  assert.equal(focused, 1);

  root.fire("click", { target: toon });
  const imageTarget = {
    closest: (selector) => (selector === ".opinion-viewer-image" ? {} : null),
  };
  dialog.fire("click", { target: imageTarget });
  assert.equal(dialog.open, false);

  root.fire("click", { target: toon });
  dialog.fire("keydown", { key: "Escape", preventDefault() {} });
  assert.equal(dialog.open, false);

  root.fire("click", { target: toon });
  image.fire("error");
  assert.equal(image.src, "https://img.test/thumb.jpg");
  assert.equal(focused, 3);
});

test("viewerDismiss distingue enlace, imagen y fondo", () => {
  const dialog = {};
  const anchor = { closest: (selector) => (selector === "a" ? {} : null) };
  const image = { closest: (selector) => (selector === ".opinion-viewer-image" ? {} : null) };
  const other = { closest: () => null };
  assert.equal(viewerDismiss(anchor, dialog), false);
  assert.equal(viewerDismiss(image, dialog), true);
  assert.equal(viewerDismiss(dialog, dialog), true);
  assert.equal(viewerDismiss(other, dialog), true);
  assert.equal(viewerDismiss(null, dialog), false);
});

test("una imagen que falla se quita de la página", () => {
  const rootListeners = new Map();
  const root = {
    ownerDocument: null,
    addEventListener(type, handler) {
      if (!rootListeners.has(type)) rootListeners.set(type, []);
      rootListeners.get(type).push(handler);
    },
    fire(type, event) {
      for (const handler of rootListeners.get(type) ?? []) handler(event);
    },
    querySelector() {
      return null;
    },
    querySelectorAll() {
      return [];
    },
    contains() {
      return true;
    },
  };
  wireOpinion(root, { topics: [], cartoons: [] });
  let removed = 0;
  const photo = {
    close() {},
    closest() {
      return null;
    },
    remove() {
      removed += 1;
    },
  };
  const image = {
    tagName: "IMG",
    closest(selector) {
      if (selector === ".opinion-viewer") return null;
      if (selector === ".opinion-ph") return photo;
      return null;
    },
  };
  root.fire("error", { target: image });
  assert.equal(removed, 1);
});

test("index.html enlaza opinion.css y no quedan reglas viejas de opinión fuera", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const opinion = html.indexOf('href="css/opinion.css"');
  const formularios = html.indexOf('href="css/formularios.css"');
  assert.ok(opinion > formularios);
  for (const file of ["../css/app.css", "../css/hemeroteca.css"]) {
    const css = readFileSync(new URL(file, import.meta.url), "utf8");
    assert.equal(/\.opinion-(item|list|title|signature|meta|summary)\b/.test(css), false, file);
  }
});

test("las secciones sin contenido no dejan un título suelto", () => {
  assert.equal(cartoonsHtml([]), "");
  assert.equal(looseHtml([]), "");
  assert.equal(discussionHtml([{ id: 1, name: "Único" }], 1), "");
});

test("sin temas, viñetas ni sueltos no se pinta el bloque de editoriales", () => {
  const html = opinionHtml({
    items: [],
    page: page({
      editorials: [column({ title: "Editorial viejo", author: null })],
    }),
  });
  assert.equal(html.includes("Lo que dicen los periódicos"), false);
  assert.equal(html.includes("Editorial viejo"), false);
  assert.match(html, /Todavía no hay artículos de opinión\./);
});
