import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  editorialDayHeadHtml,
  editorialDays,
  editorialHtml,
  editorialItemHtml,
  editorialItemsHtml,
  editorialMoreHtml,
} from "../js/editorial.js";

const item = (overrides = {}) => ({
  id: 1,
  title: "La crisis del agua",
  source_id: "elpais",
  source_name: "El País",
  url: "https://elpais.com/opinion/editorial-agua",
  first_seen: "2026-12-23T12:00:00+00:00",
  ...overrides,
});

const NOW = new Date("2026-12-27T10:00:00+01:00");

test("editorialItemHtml pinta medio y titular con enlace externo, sin fecha", () => {
  const html = editorialItemHtml(item());
  assert.match(html, /<article class="editorial-item">/);
  assert.match(html, /<p class="editorial-paper">El País<\/p>/);
  assert.match(
    html,
    /<h3 class="editorial-title"><a class="editorial-link" href="https:\/\/elpais\.com\/opinion\/editorial-agua" target="_blank" rel="noopener noreferrer">La crisis del agua<\/a><\/h3>/,
  );
  assert.equal(html.includes("<time"), false);
});

test("editorialDays agrupa por día de Madrid, no por el de UTC", () => {
  const days = editorialDays([
    item({ id: 1, first_seen: "2026-12-26T23:32:18+00:00" }),
    item({ id: 2, first_seen: "2026-12-26T22:05:01+00:00" }),
    item({ id: 3, first_seen: "2026-12-26T06:30:59+00:00" }),
    item({ id: 4, first_seen: "no-es-fecha" }),
  ]);
  assert.deepEqual(
    days.map((day) => [day.key, day.items.map(({ id }) => id)]),
    [["2026-12-27", [1]], ["2026-12-26", [2, 3]], ["", [4]]],
  );
  assert.deepEqual(editorialDays(), []);
});

test("editorialDayHeadHtml marca hoy, ayer, los demás días y el año si es otro", () => {
  const text = (key) =>
    editorialDayHeadHtml(key, NOW).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  assert.equal(text("2026-12-27"), "27 Hoy domingo diciembre");
  assert.equal(text("2026-12-26"), "26 Ayer sábado diciembre");
  assert.equal(text("2026-12-05"), "5 sábado diciembre");
  assert.equal(text("2025-12-31"), "31 miércoles diciembre de 2025");
  assert.equal(text(""), "Sin fecha");
  assert.match(editorialDayHeadHtml("2026-12-05", NOW), /datetime="2026-12-05"/);
});

test("editorialItemHtml escapa todo texto y atributo", () => {
  const evil = `"><script>alert(1)</script><b>x</b>&`;
  const html = editorialItemHtml(
    item({
      source_name: evil,
      title: evil,
      url: `https://x.test/?a=${evil}`,
    }),
  );
  assert.equal(html.includes("<script>"), false);
  assert.equal(html.includes("<b>x</b>"), false);
  assert.equal(html.includes('"><script>'), false);
  assert.ok(html.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
  assert.ok(html.includes("&quot;&gt;&lt;script&gt;"));
});

test("editorialItemsHtml concatena y queda vacío sin items", () => {
  assert.equal(editorialItemsHtml([]), "");
  assert.equal(editorialItemsHtml(), "");
  const html = editorialItemsHtml([
    item({ id: 1, title: "Uno" }),
    item({ id: 2, title: "Dos" }),
  ]);
  assert.equal((html.match(/class="editorial-item"/g) ?? []).length, 2);
  assert.match(html, /Uno/);
  assert.match(html, /Dos/);
});

test("editorialMoreHtml solo pinta el botón si quedan editoriales", () => {
  assert.equal(
    editorialMoreHtml(12, 10),
    '<button type="button" class="btn btn-secondary editorial-more" data-editorial-more>Cargar más</button>',
  );
  assert.equal(editorialMoreHtml(10, 10), "");
  assert.equal(editorialMoreHtml(9, 10), "");
  assert.equal(editorialMoreHtml("12", 10), "");
  assert.equal(editorialMoreHtml(12, "x"), editorialMoreHtml(12, 0));
  assert.equal(editorialMoreHtml(null, null), "");
});

test("editorialHtml pinta la página con lista y botón de cargar más", () => {
  const html = editorialHtml({ items: [item()], total: 3 });
  assert.match(html, /<div class="editorial-page">/);
  assert.match(html, /<header class="editorial-head"><h1>Editorial<\/h1><\/header>/);
  assert.match(html, /<div class="editorial-list" data-editorial-list>/);
  assert.match(html, /data-editorial-more-row/);
  assert.match(html, /data-editorial-more>Cargar más<\/button>/);

  const twoDays = editorialHtml(
    { items: [item(), item({ id: 2, first_seen: "2026-12-22T12:00:00+00:00" })], total: 2 },
    NOW,
  );
  assert.deepEqual(
    [...twoDays.matchAll(/data-editorial-day="([^"]*)"/g)].map((match) => match[1]),
    ["2026-12-23", "2026-12-22"],
  );

  const complete = editorialHtml({ items: [item()], total: 1 });
  assert.equal(complete.includes("data-editorial-more>Cargar más"), false);

  const empty = editorialHtml({ items: [], total: 0 });
  assert.match(
    empty,
    /<div class="empty"><p>Todavía no hay editoriales\.<\/p><\/div>/,
  );
  assert.equal(empty.includes("data-editorial-more"), false);
});

test("index.html enlaza editorial.css tras opinion.css", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const opinion = html.indexOf('href="css/opinion.css"');
  const editorial = html.indexOf('href="css/editorial.css"');
  assert.ok(opinion > -1);
  assert.ok(editorial > opinion);
  const css = readFileSync(
    new URL("../css/editorial.css", import.meta.url),
    "utf8",
  );
  assert.equal(/overflow-x\s*:\s*(auto|scroll)/.test(css), false);
});

test("editorialDays agrupa por date y, si falta, por first_seen", () => {
  const days = editorialDays([
    item({
      id: 1,
      date: "2026-12-20T11:00:00+00:00",
      first_seen: "2026-12-27T12:00:00+00:00",
    }),
    item({ id: 2, first_seen: "2026-12-26T12:00:00+00:00" }),
    item({
      id: 3,
      date: "",
      first_seen: "2026-12-25T12:00:00+00:00",
    }),
    item({
      id: 4,
      date: null,
      first_seen: "2026-12-24T12:00:00+00:00",
    }),
  ]);
  assert.deepEqual(
    days.map((day) => [day.key, day.items.map(({ id }) => id)]),
    [
      ["2026-12-20", [1]],
      ["2026-12-26", [2]],
      ["2026-12-25", [3]],
      ["2026-12-24", [4]],
    ],
  );

  const html = editorialHtml(
    {
      items: [
        item({
          id: 1,
          date: "2026-12-20T11:00:00+00:00",
          first_seen: "2026-12-27T12:00:00+00:00",
        }),
      ],
      total: 1,
    },
    NOW,
  );
  assert.match(html, /data-editorial-day="2026-12-20"/);
});
