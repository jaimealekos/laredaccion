import test from "node:test";
import assert from "node:assert/strict";

import {
  OUTLOOK_CELL,
  OUTLOOK_MAX,
  blockShare,
  outlookAnchor,
  outlookHtml,
  outlookItems,
  sourceNames,
  thermometerHtml,
} from "../js/outlook.js";

const story = (id, extra = {}) => ({ id, ...extra });

test("outlookItems quita repetidas y las de Portada, corta en 4, filtra nuevas y no modifica", () => {
  const items = [
    story(1),
    story(2),
    story("1"),
    story(3),
    story(4),
    story(5),
    story(null),
    { title: "sin id" },
  ];
  const before = JSON.stringify(items);
  const result = outlookItems({ items, feedItems: [story(2)] });
  assert.equal(OUTLOOK_CELL, 12);
  assert.equal(OUTLOOK_MAX, 4);
  assert.deepEqual(result.map((item) => item.id), [1, 3, 4, 5]);
  assert.equal(JSON.stringify(items), before);

  const fresh = outlookItems({
    items,
    feedItems: [story(2)],
    newIds: new Set(["3", "5"]),
    onlyNew: true,
  });
  assert.deepEqual(fresh.map((item) => item.id), [3, 5]);
  assert.equal(JSON.stringify(items), before);
});

test("outlookAnchor elige la celda 12 o la última y -1 sin celdas", () => {
  assert.equal(outlookAnchor(39), 11);
  assert.equal(outlookAnchor(12), 11);
  assert.equal(outlookAnchor(5), 4);
  assert.equal(outlookAnchor(0), -1);
});

test("sourceNames une los medios sin repetir como los escribe en castellano", () => {
  assert.equal(sourceNames({ sources: [{ name: "ABC" }] }), "ABC");
  assert.equal(
    sourceNames({ sources: [{ name: "ABC" }, { name: "El Mundo" }] }),
    "ABC y El Mundo",
  );
  assert.equal(
    sourceNames({ sources: [{ name: "El País" }, { name: "infoLibre" }, { name: "El País" }] }),
    "El País e infoLibre",
  );
  assert.equal(sourceNames({}), "");
});

test("outlookHtml pinta la sección, un enlace por noticia, escapa y omite la hora si falta", () => {
  assert.equal(outlookHtml([]), "");
  assert.equal(outlookHtml(null), "");

  const nowMs = Date.parse("2026-12-26T21:00:00Z");
  const withTime = {
    id: 123,
    title: "Titular <b>propio</b>",
    lead: { first_seen: "2026-12-26T18:00:00Z" },
    sources: [{ name: "El País" }, { name: "info<i>Libre</i>" }],
  };
  const html = outlookHtml([withTime], nowMs);
  assert.match(html, /<section class="outlook" aria-labelledby="outlook-title">/);
  assert.ok(html.includes('<h2 class="outlook-title" id="outlook-title">Lo que casi nadie cuenta</h2>'));
  assert.ok(html.includes('<p class="outlook-note">Noticias importantes que solo llevan uno o dos medios.</p>'));
  assert.equal((html.match(/<a /g) ?? []).length, 1);
  assert.ok(html.includes('href="#/historia/123"'));
  assert.equal(html.includes("<b>propio</b>"), false);
  assert.ok(html.includes("Titular &lt;b&gt;propio&lt;/b&gt;"));
  assert.equal(html.includes("<i>Libre</i>"), false);
  assert.ok(html.includes("info&lt;i&gt;Libre&lt;/i&gt;"));
  assert.match(html, /<time class="outlook-time" datetime="2026-12-26T18:00:00Z">hace 3 h<\/time>/);

  const noTime = outlookHtml([{ id: 9, title: "Sin hora", sources: [{ name: "ABC" }] }], nowMs);
  assert.equal(noTime.includes("<time"), false);
});

test("blockShare calcula porcentaje y texto, y no da nada con total 0", () => {
  assert.deepEqual(blockShare({ llevan: 8, total: 10 }), {
    percent: 80,
    text: "8 de 10 medios",
  });
  assert.deepEqual(blockShare({ llevan: 1, total: 1 }), {
    percent: 100,
    text: "1 de 1 medio",
  });
  assert.equal(blockShare({ llevan: 0, total: 0 }), null);
  assert.equal(blockShare({ llevan: 2, total: 0 }), null);
});

test("thermometerHtml ordena los bloques, oculta el vacío y pinta el no disponible", () => {
  const termometro = {
    disponible: true,
    izquierda: [
      {
        story: { id: 123, title: "Titular propio" },
        bloques: {
          izquierda: { llevan: 8, total: 10 },
          centro: { llevan: 2, total: 4 },
          derecha: { llevan: 2, total: 14 },
        },
      },
    ],
    derecha: [
      {
        story: { id: 456, title: "Otro titular" },
        bloques: {
          izquierda: { llevan: 1, total: 10 },
          centro: { llevan: 0, total: 0 },
          derecha: { llevan: 7, total: 14 },
        },
      },
    ],
  };
  const html = thermometerHtml(termometro);
  assert.ok(html.includes('<h1>Termómetro</h1>'));
  assert.ok(html.includes("Cómo se mide."));
  assert.ok(html.includes('id="thermo-left">Lo destaca la izquierda</h2>'));
  assert.ok(html.includes('id="thermo-right">Lo destaca la derecha</h2>'));

  const left = html.slice(html.indexOf('id="thermo-left"'), html.indexOf('id="thermo-right"'));
  assert.ok(left.indexOf(">Izquierda</span>") < left.indexOf(">Centro</span>"));
  assert.ok(left.indexOf(">Centro</span>") < left.indexOf(">Derecha</span>"));
  assert.match(left, /class="thermo-block is-main"><span class="thermo-name">Izquierda/);
  assert.equal((left.match(/aria-hidden="true"/g) ?? []).length >= 3, true);
  assert.ok(html.includes('style="width:80%"'));
  assert.ok(html.includes("8 de 10 medios"));

  const right = html.slice(html.indexOf('id="thermo-right"'));
  const firstBlock = right.slice(right.indexOf("thermo-block"), right.indexOf("</li>"));
  assert.match(firstBlock, /thermo-block is-main"><span class="thermo-name">Derecha/);
  assert.equal(right.includes(">Centro</span>"), false);

  const unavailable = thermometerHtml({ disponible: false, izquierda: [], derecha: [] });
  assert.ok(unavailable.includes("<p>El Termómetro no está disponible ahora mismo.</p>"));
  assert.ok(unavailable.includes("<p>Hacen falta al menos cuatro medios de cada lado con su portada recogida.</p>"));
  assert.equal(unavailable.includes("thermo-method"), false);

  const empty = thermometerHtml({ disponible: true, izquierda: [], derecha: [] });
  assert.ok(empty.includes("Ahora mismo no hay ninguna noticia que la izquierda destaque mucho más."));
  assert.ok(empty.includes("Ahora mismo no hay ninguna noticia que la derecha destaque mucho más."));
  assert.ok(empty.includes("Cómo se mide."));
});
