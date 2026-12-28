import test from "node:test";
import assert from "node:assert/strict";

import {
  changeHtml,
  storyChange,
  turnAttribute,
  turnTime,
} from "../js/changes.js";

const turnStory = {
  cambio: { tipo: "giro", texto: "  El juez envía a prisión sin fianza al exalcalde  ", at: "2026-12-26T18:00:00Z" },
};
const riseStory = {
  cambio: { tipo: "sube", portadas: 12, antes: 5, at: "2026-12-26T18:00:00Z" },
};

test("storyChange valida giros y subidas y descarta cambios inválidos", () => {
  assert.deepEqual(storyChange(turnStory), {
    kind: "turn",
    text: "El juez envía a prisión sin fianza al exalcalde",
    at: "2026-12-26T18:00:00Z",
  });
  assert.deepEqual(storyChange(riseStory), {
    kind: "rise",
    text: "de 5 a 12 portadas en unas horas",
    at: "2026-12-26T18:00:00Z",
  });
  assert.equal(storyChange({ cambio: { tipo: "giro", texto: "   " } }), null);
  assert.equal(storyChange({ cambio: { tipo: "otro", texto: "Algo" } }), null);
  assert.equal(storyChange({}), null);
  assert.equal(storyChange({ cambio: { tipo: "sube", portadas: 12, antes: 12 } }), null);
  assert.equal(storyChange({ cambio: { tipo: "sube", portadas: 12.5, antes: 5 } }), null);
  assert.equal(storyChange({ cambio: { tipo: "sube", portadas: 12, antes: "5" } }), null);
});

test("changeHtml pinta el giro y la subida escapando el texto", () => {
  const turn = changeHtml(turnStory);
  assert.match(turn, /^<p class="story-change change-turn">/);
  assert.match(turn, /<span class="change-label">Novedad:<\/span> El juez envía a prisión sin fianza al exalcalde/);

  const rise = changeHtml(riseStory);
  assert.match(rise, /^<p class="story-change change-rise">/);
  assert.match(rise, /<span class="change-label">Sube:<\/span> de 5 a 12 portadas en unas horas/);

  const escaped = changeHtml({ cambio: { tipo: "giro", texto: "Detenido <b>el</b>" } });
  assert.equal(escaped.includes("<b>"), false);
  assert.ok(escaped.includes("Detenido &lt;b&gt;el&lt;/b&gt;"));
  assert.equal(changeHtml({}), "");
});

test("turnTime y turnAttribute dan la hora del giro solo cuando es válida", () => {
  const at = Date.parse("2026-12-26T18:00:00Z");
  assert.equal(turnTime(turnStory), at);
  assert.equal(turnTime(riseStory), null);
  assert.equal(turnTime({ cambio: { tipo: "giro", texto: "Hecho", at: "no-es-fecha" } }), null);
  assert.equal(turnTime({}), null);
  assert.equal(turnAttribute(turnStory), ` data-turn="${at}"`);
  assert.equal(turnAttribute(riseStory), "");
  assert.equal(turnAttribute({}), "");
});
