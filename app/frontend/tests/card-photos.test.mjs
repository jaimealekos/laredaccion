import test from "node:test";
import assert from "node:assert/strict";

import { cardPhotosHtml } from "../js/card-photos.js";

const URLS = ["https://a.test/1.jpg", "https://b.test/2.jpg", "https://c.test/3.jpg"];

test("cardPhotosHtml pide solo la primera foto y cuenta todas", () => {
  const html = cardPhotosHtml(URLS, "#/historia/1", { variant: "card-media" });
  assert.equal(html.match(/<img /g).length, 3);
  assert.equal(html.match(/ src="/g).length, 1);
  assert.ok(html.includes(' src="https://a.test/1.jpg"') && html.includes('loading="lazy"'));
  assert.ok(html.includes(">1/3</span>"));
  assert.ok(html.includes('class="card-media"') && html.includes('href="#/historia/1"'));
});

test("cardPhotosHtml: una sola foto no lleva contador y sin fotos no pinta nada", () => {
  assert.match(cardPhotosHtml(URLS.slice(0, 1), "#", { variant: "card-media" }), /gallery-count"[^>]* hidden/);
  assert.equal(cardPhotosHtml([], "#", { variant: "card-media" }), "");
});

test("cardPhotosHtml: la apertura no espera y los datos van escapados", () => {
  const html = cardPhotosHtml(['https://a.test/"x', 'https://b.test/"y'], '"#', {
    variant: "opening-media",
    eager: true,
  });
  assert.ok(html.includes('fetchpriority="high"') && !html.includes('loading="lazy"'));
  assert.ok(!html.includes('/"x') && !html.includes('/"y') && !html.includes('""#'));
});
