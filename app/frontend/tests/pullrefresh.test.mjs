import test from "node:test";
import assert from "node:assert/strict";

import {
  PULL_THRESHOLD,
  createPullToRefresh,
  isStandalone,
  pullProgress,
} from "../js/pullrefresh.js";

function fakeClassList() {
  const values = new Set();
  return {
    add(...names) {
      for (const name of names) values.add(name);
    },
    remove(...names) {
      for (const name of names) values.delete(name);
    },
    toggle(name, force) {
      if (force === undefined) {
        if (values.has(name)) values.delete(name);
        else values.add(name);
      } else if (force) values.add(name);
      else values.delete(name);
    },
    contains(name) {
      return values.has(name);
    },
  };
}

function fakeIndicator() {
  const text = { textContent: "Tira para actualizar" };
  const properties = {};
  return {
    text,
    properties,
    classList: fakeClassList(),
    style: {
      setProperty(name, value) {
        properties[name] = value;
      },
    },
    querySelector(selector) {
      return selector === ".pull-refresh-text" ? text : null;
    },
  };
}

function fakeEnvironment() {
  const listeners = new Map();
  const doc = {
    documentElement: { scrollTop: 0 },
    addEventListener(type, handler) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(handler);
    },
    removeEventListener(type, handler) {
      const list = listeners.get(type) ?? [];
      const index = list.indexOf(handler);
      if (index !== -1) list.splice(index, 1);
    },
    querySelector() {
      return null;
    },
    fire(type, event = {}) {
      for (const handler of listeners.get(type) ?? []) handler(event);
    },
  };
  const win = { scrollY: 0, innerHeight: 800, location: { reload() {} } };
  return { doc, win };
}

function touchEvent(y, x = 100) {
  let prevented = false;
  return {
    touches: [{ clientX: x, clientY: y }],
    cancelable: true,
    preventDefault() {
      prevented = true;
    },
    get prevented() {
      return prevented;
    },
  };
}

test("isStandalone detecta iOS y display-mode", () => {
  assert.equal(isStandalone({ standalone: true }, () => ({ matches: false })), true);
  assert.equal(
    isStandalone({ standalone: false }, (query) => ({
      matches: query === "(display-mode: standalone)",
    })),
    true,
  );
  assert.equal(isStandalone({ standalone: false }, () => ({ matches: false })), false);
  assert.equal(isStandalone(null, () => { throw new Error("x"); }), false);
});

test("pullProgress aplica resistencia y umbral", () => {
  assert.deepEqual(pullProgress(0), { distance: 0, ready: false });
  assert.deepEqual(pullProgress(-50), { distance: 0, ready: false });
  assert.deepEqual(pullProgress(PULL_THRESHOLD * 2), {
    distance: PULL_THRESHOLD,
    ready: true,
  });
  assert.deepEqual(pullProgress(1000), { distance: 104, ready: true });
});

test("en navegador normal no se activa ni engancha listeners", () => {
  const { doc, win } = fakeEnvironment();
  const controller = createPullToRefresh({
    doc,
    win,
    standalone: false,
    indicator: fakeIndicator(),
  });
  assert.equal(controller.enabled, false);
  doc.fire("touchstart", touchEvent(100));
  assert.equal(doc.querySelector("dialog[open]"), null);
});

test("tirar abajo desde arriba recarga solo al pasar el umbral", () => {
  const { doc, win } = fakeEnvironment();
  const indicator = fakeIndicator();
  let reloads = 0;
  const controller = createPullToRefresh({
    doc,
    win,
    standalone: true,
    indicator,
    reload: () => {
      reloads += 1;
    },
    setTimer: (callback) => {
      callback();
      return 1;
    },
    clearTimer() {},
  });

  // Un gesto corto se queda en «Tira para actualizar» y no recarga.
  doc.fire("touchstart", touchEvent(100));
  const shortMove = touchEvent(160);
  doc.fire("touchmove", shortMove);
  assert.equal(shortMove.prevented, true);
  assert.equal(indicator.text.textContent, "Tira para actualizar");
  assert.equal(indicator.classList.contains("is-ready"), false);
  doc.fire("touchend");
  assert.equal(reloads, 0);
  assert.equal(indicator.classList.contains("is-visible"), false);

  // Tirón largo: avisa de soltar y recarga al terminar.
  doc.fire("touchstart", touchEvent(100));
  const longMove = touchEvent(260);
  doc.fire("touchmove", longMove);
  assert.equal(indicator.text.textContent, "Suelta para actualizar");
  assert.equal(indicator.classList.contains("is-ready"), true);
  doc.fire("touchend");
  assert.equal(reloads, 1);
  assert.equal(indicator.text.textContent, "Actualizando…");
  assert.equal(controller.isRefreshing(), true);
});

test("no interfiere si la página no está arriba o si el gesto es horizontal", () => {
  const { doc, win } = fakeEnvironment();
  const indicator = fakeIndicator();
  let reloads = 0;
  createPullToRefresh({
    doc,
    win,
    standalone: true,
    indicator,
    reload: () => {
      reloads += 1;
    },
  });
  win.scrollY = 100;
  doc.fire("touchstart", touchEvent(100));
  const move = touchEvent(260);
  doc.fire("touchmove", move);
  assert.equal(move.prevented, false);
  assert.equal(indicator.classList.contains("is-visible"), false);
  doc.fire("touchend");
  assert.equal(reloads, 0);

  win.scrollY = 0;
  doc.fire("touchstart", touchEvent(100, 100));
  const horizontal = touchEvent(102, 220);
  doc.fire("touchmove", horizontal);
  assert.equal(horizontal.prevented, false);
  doc.fire("touchend");
  assert.equal(reloads, 0);
});
