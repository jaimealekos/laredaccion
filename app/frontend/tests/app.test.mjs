import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const appSource = readFileSync(
  new URL("../js/app.js", import.meta.url),
  "utf8",
);
const indexHtml = readFileSync(
  new URL("../index.html", import.meta.url),
  "utf8",
);

test("loadMore marca el final con páginas vacías o incompletas", () => {
  const loadMore = /async function loadMore\(\)[\s\S]*?\n\}/.exec(appSource);
  assert.ok(loadMore, "falta loadMore");
  assert.match(
    loadMore[0],
    /segunda\.done = items\.length < feed\.limit;/,
  );
});

test("el interruptor Solo nuevas está tras las pestañas y antes del buscador", () => {
  const tabsEnd = indexHtml.indexOf('id="tabs"');
  const switchPos = indexHtml.indexOf('id="tabs-only-new"');
  const searchPos = indexHtml.indexOf('id="search-form"');
  assert.ok(tabsEnd >= 0 && switchPos > tabsEnd && searchPos > switchPos);
  assert.match(
    indexHtml,
    /<label class="switch tabs-only-new" id="tabs-only-new" hidden>/,
  );
});

test("la ruta #/acerca pinta la página Acerca de", () => {
  assert.match(appSource, /if \(segments\[0\] === "acerca"\)/);
  assert.match(appSource, /function renderAcerca\(/);
  for (const dato of ["PROGRAM_VERSION", "SINOPSIS_PROGRAMA", "Jaime Alekos Miralles", "REPOSITORY_URL"]) {
    assert.ok(/async function renderAcerca[\s\S]*?\n\}/.exec(appSource)[0].includes(dato), `falta ${dato}`);
  }
});

test("loadSegunda no repinta lo de arriba cuando la Segunda va a continuación", () => {
  const load = /async function loadSegunda\(feed\)[\s\S]*?\n\}/.exec(appSource);
  assert.ok(load, "falta loadSegunda");
  assert.match(load[0], /atTop/);
  assert.match(load[0], /insertSegundaContinuation\(feed, feedElement\)/);
  const insert = /function insertSegundaContinuation\([\s\S]*?\n\}/.exec(appSource);
  assert.ok(insert, "falta insertSegundaContinuation");
  assert.match(insert[0], /area\.before\(\.\.\.nodes\)/);
  assert.match(insert[0], /readTracker\.observe\(node\)/);
});

test("la búsqueda vacía explica que los términos cortos o comunes no cuentan", () => {
  assert.match(appSource, /data\.ignored_terms/);
  assert.match(
    appSource,
    /Las palabras muy cortas o comunes no cuentan en la búsqueda/,
  );
});
