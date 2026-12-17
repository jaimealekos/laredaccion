import test from "node:test";
import assert from "node:assert/strict";

import {
  READ_STORAGE_KEY,
  boxFullyVisible,
  createReadTracker,
  loadReadState,
  markStoryRead,
  saveReadState,
} from "../js/readstate.js";

function memoryStorage() {
  const values = new Map();
  return {
    writes: 0,
    getItem(key) {
      return values.has(key) ? values.get(key) : null;
    },
    setItem(key, value) {
      this.writes += 1;
      values.set(key, value);
    },
  };
}

function fakeElement(story, rect) {
  return {
    dataset: { story: String(story) },
    rect,
    matches(selector) {
      return selector === "[data-story]";
    },
    getBoundingClientRect() {
      return this.rect;
    },
  };
}

function fakeWindow() {
  const listeners = new Map();
  return {
    innerHeight: 800,
    addEventListener(type, handler) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(handler);
    },
    removeEventListener(type, handler) {
      const list = listeners.get(type) ?? [];
      const index = list.indexOf(handler);
      if (index !== -1) list.splice(index, 1);
    },
    dispatch(type) {
      for (const handler of listeners.get(type) ?? []) handler();
    },
  };
}

function fakeDoc() {
  return {
    documentElement: { clientHeight: 800 },
    querySelector(selector) {
      if (selector !== ".tabs") return null;
      return { getBoundingClientRect: () => ({ top: 0, bottom: 48 }) };
    },
  };
}

test("el registro de leídas guarda ids válidos y no duplica", () => {
  const storage = memoryStorage();
  assert.deepEqual(loadReadState(storage), {});

  let read = markStoryRead({}, 7, 1000);
  assert.deepEqual(read, { "7": 1000 });
  assert.equal(markStoryRead(read, "7", 2000), read);
  assert.equal(markStoryRead(read, "", 3000), read);

  saveReadState({ ...read, malo: 1, 8: Number.NaN }, storage);
  assert.deepEqual(loadReadState(storage), { "7": 1000 });

  storage.setItem(READ_STORAGE_KEY, "no es json");
  assert.deepEqual(loadReadState(storage), {});
});

test("solo cuenta como leída la caja entera dentro de la franja visible", () => {
  const bounds = { top: 48, bottom: 800 };

  assert.equal(boxFullyVisible({ top: 120, bottom: 700 }, bounds), true);
  assert.equal(boxFullyVisible({ top: 120, bottom: 801 }, bounds), true);
  assert.equal(boxFullyVisible({ top: 40, bottom: 700 }, bounds), false);
  assert.equal(boxFullyVisible({ top: 120, bottom: 810 }, bounds), false);
  assert.equal(boxFullyVisible({ top: 500, bottom: 950 }, bounds), false);
  assert.equal(boxFullyVisible({ top: -200, bottom: 40 }, bounds), false);
  // Caja más alta que la pantalla: se marca cuando su última línea ha entrado.
  assert.equal(boxFullyVisible({ top: -200, bottom: 790 }, bounds), true);
  assert.equal(boxFullyVisible({ top: 100, bottom: 900 }, bounds), false);
});

test("el observador marca al cargar y al bajar el scroll, no antes", () => {
  const storage = memoryStorage();
  const win = fakeWindow();
  const doc = fakeDoc();
  const changes = [];
  const tracker = createReadTracker({
    storage,
    doc,
    win,
    now: () => 1234,
    onChange: (read) => changes.push(read),
  });
  const visible = fakeElement(10, { top: 100, bottom: 700 });
  const below = fakeElement(11, { top: 850, bottom: 1200 });
  const container = {
    querySelectorAll(selector) {
      return selector === "[data-story]" ? [visible, below] : [];
    },
  };

  tracker.observe(container);

  assert.equal(tracker.isRead(10), true);
  assert.equal(tracker.isRead(11), false);
  assert.deepEqual(loadReadState(storage), { "10": 1234 });
  assert.equal(storage.writes, 1);
  assert.equal(changes.length, 1);

  // Al bajar el scroll la tarjeta de abajo entra entera y se marca.
  below.rect = { top: 120, bottom: 760 };
  win.dispatch("scroll");

  assert.equal(tracker.isRead(11), true);
  assert.deepEqual(loadReadState(storage), { "10": 1234, "11": 1234 });
  assert.equal(changes.length, 2);

  // Si la caja solo asoma parcialmente, no se marca.
  const partial = fakeElement(12, { top: 300, bottom: 900 });
  tracker.observe(partial);
  assert.equal(tracker.isRead(12), false);
});

test("al salir de la portada se dejan de observar sus cajas", () => {
  const storage = memoryStorage();
  const win = fakeWindow();
  const tracker = createReadTracker({ storage, doc: fakeDoc(), win });
  const card = fakeElement(20, { top: 300, bottom: 900 });

  tracker.observe(card);
  tracker.clear();
  card.rect = { top: 100, bottom: 700 };
  win.dispatch("scroll");

  assert.equal(tracker.isRead(20), false);
  assert.deepEqual(loadReadState(storage), {});
  tracker.stop();
});
