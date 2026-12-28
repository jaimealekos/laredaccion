import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { playLogo, setupLogo } from "../js/logo.js";

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const PARTS = ["tilde", "c1", "c2", "dot", "o", "n"];

function fakeElement(extra = {}) {
  const listeners = {};
  const classes = new Set();
  return {
    classList: { add: (name) => classes.add(name), remove: (name) => classes.delete(name) },
    addEventListener: (type, handler) => { listeners[type] = handler; },
    emit: (type, event = {}) => listeners[type](event),
    playing: () => classes.has("is-playing"),
    ...extra,
  };
}

function setup() {
  const svg = fakeElement();
  const trigger = fakeElement({ querySelector: () => svg });
  setupLogo(trigger);
  return { svg, trigger };
}

test("la escena empieza con el ratón, no con el dedo", () => {
  const { svg, trigger } = setup();
  trigger.emit("pointerenter", { pointerType: "touch" });
  assert.equal(svg.playing(), false);
  trigger.emit("pointerenter", { pointerType: "mouse" });
  assert.equal(svg.playing(), true);
});

test("la cabecera no se anima: solo «Acerca de» prepara el logotipo", () => {
  const app = read("frontend/js/app.js");
  assert.equal(app.match(/setupLogo\(/g).length, 1);
  assert.match(/async function renderAcerca[\s\S]*?\n\}/.exec(app)[0], /setupLogo\(title\)/);
});

test("solo el final de la tilde acaba la escena", () => {
  const { svg } = setup();
  playLogo(svg);
  svg.emit("animationend", { animationName: "laredaccion-o" });
  assert.equal(svg.playing(), true);
  svg.emit("animationend", { animationName: "laredaccion-tilde" });
  assert.equal(svg.playing(), false);
});

test("la cabecera lleva el logotipo con todas sus piezas", () => {
  const logo = read("frontend/index.html").match(/<a class="brand"[\s\S]*?<\/a>/)[0];
  const css = read("frontend/css/logo.css");
  assert.match(logo, /role="img" aria-label="La Redacción"/);
  for (const part of PARTS) {
    assert.ok(logo.includes(`laredaccion-part-${part}"`), `falta ${part} en la cabecera`);
    assert.ok(css.includes(`@keyframes laredaccion-${part} `), `falta la animación de ${part}`);
  }
});

test("los letreros del README cumplen el formato del manual de estilo", () => {
  for (const name of ["wordmark.svg", "wordmark-dark.svg"]) {
    const svg = read(`../docs/assets/${name}`);
    assert.match(svg, /viewBox="0 -1000 \d+ 1300"/);
    assert.match(svg, /var\(--wordmark-start, 1000ms\) var\(--wordmark-repeat, infinite\)/);
    assert.match(svg, /prefers-reduced-motion: reduce/);
    assert.doesNotMatch(svg, /@font-face|https?:\/\/(?!www\.w3\.org)/);
    for (const [, frames] of svg.matchAll(/@keyframes [\w-]+ \{\n([\s\S]*?)\n\}/g)) {
      const transforms = [...frames.matchAll(/transform: ([^;]+);/g)].map((match) => match[1]);
      assert.equal(transforms[0], transforms.at(-1), "la escena no acaba como empieza");
    }
  }
});

test("con movimiento reducido la escena no empieza", (t) => {
  globalThis.matchMedia = () => ({ matches: true });
  t.after(() => { delete globalThis.matchMedia; });
  const { svg, trigger } = setup();
  trigger.emit("pointerenter", { pointerType: "mouse" });
  assert.equal(svg.playing(), false);
});
