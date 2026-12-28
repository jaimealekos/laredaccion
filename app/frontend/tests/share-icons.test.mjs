import test from "node:test";
import assert from "node:assert/strict";

import { shareIconsHtml } from "../js/share-icons.js";

test("shareIconsHtml pinta un enlace por red, el sobre del correo y el botón de copiar", () => {
  const html = shareIconsHtml({
    title: "Huelga & #1 en España",
    url: "https://www.laredaccion.org.es/historia/7?a=1&b=2",
  });

  assert.match(html, /^<ul class="share-icons" aria-label="Compartir la noticia">/);
  assert.equal((html.match(/<li>/g) ?? []).length, 7);
  assert.equal((html.match(/<a /g) ?? []).length, 6);

  for (const label of [
    "Compartir en WhatsApp",
    "Compartir en Telegram",
    "Compartir en X",
    "Compartir en Facebook",
    "Compartir en LinkedIn",
    "Compartir por correo electrónico",
  ]) {
    assert.ok(html.includes(`aria-label="${label}"`), label);
    assert.ok(html.includes(`title="${label}"`), label);
  }

  const email = html.match(/<a [^>]*href="mailto:[^"]*"[^>]*>/)?.[0] ?? "";
  assert.ok(email.length > 0);
  assert.equal(email.includes("target="), false);

  const externalLinks = html.match(/<a [^>]*href="https?:\/\/[^"]*"[^>]*>/g) ?? [];
  assert.equal(externalLinks.length, 5);
  for (const link of externalLinks) {
    assert.ok(link.includes('target="_blank"'), link);
    assert.ok(link.includes('rel="noopener noreferrer"'), link);
  }

  const svgs = html.match(/<svg [^>]*>/g) ?? [];
  assert.equal(svgs.length, 7);
  for (const svg of svgs) {
    assert.ok(svg.includes('aria-hidden="true"'), svg);
    assert.ok(svg.includes('width="18"'), svg);
    assert.ok(svg.includes('height="18"'), svg);
    assert.ok(svg.includes('fill="currentColor"'), svg);
  }

  assert.match(
    html,
    /<button type="button" class="share-icon share-copy" data-share-copy data-share-url="https:\/\/www\.laredaccion\.org\.es\/historia\/7\?a=1&amp;b=2" aria-label="Copiar enlace" title="Copiar enlace">/,
  );
});

test("shareIconsHtml escapa los atributos y aguanta título o URL vacíos", () => {
  const html = shareIconsHtml({ title: 'A "b" <c>', url: "https://x.es/a?x=1&y=2" });

  assert.ok(html.includes("&amp;"));
  assert.equal(html.includes("<c>"), false);
  assert.equal(html.includes('"b"'), false);

  const empty = shareIconsHtml({});
  assert.match(empty, /class="share-icons"/);
  assert.match(empty, /data-share-copy/);
});
