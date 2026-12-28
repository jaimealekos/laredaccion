import test from "node:test";
import assert from "node:assert/strict";

import {
  ONLY_NEW_STORAGE_KEY,
  READ_STORAGE_KEY,
  boxFullyVisible,
  createReadTracker,
  filterNewStories,
  isStoryRead,
  loadOnlyNew,
  loadReadState,
  markStoryRead,
  saveOnlyNew,
  saveReadState,
} from "../js/readstate.js";

function memoryStorage() {
  const values = new Map();
  return {
    writes: 0,
    getItem(key) {
      return values.has(key) ? values.get(key) : null;
    },
    removeItem: (key) => values.delete(key),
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


test("el filtro Solo nuevas se guarda y filtra por ids nuevos", () => {
  const storage = memoryStorage();
  assert.equal(loadOnlyNew(storage), false);
  saveOnlyNew(true, storage);
  assert.equal(storage.getItem(ONLY_NEW_STORAGE_KEY), "1");
  assert.equal(loadOnlyNew(storage), true);
  saveOnlyNew(false, storage);
  assert.equal(loadOnlyNew(storage), false);

  const stories = [{ id: 1 }, { id: 2 }, { id: 3 }, { id: null }, null];
  assert.deepEqual(filterNewStories(stories, new Set(["2", "3"])), [
    { id: 2 },
    { id: 3 },
  ]);
  assert.deepEqual(filterNewStories(stories, ["1"]), [{ id: 1 }]);
  assert.deepEqual(filterNewStories(null, ["1"]), []);
});

test("la lectura con giro exige haberla visto a la hora del giro o después", () => {
  const read = { "7": 1000 };
  assert.equal(isStoryRead(read, "7"), true);
  assert.equal(isStoryRead(read, "7", 1000), true);
  assert.equal(isStoryRead(read, "7", 2000), false);
  assert.equal(isStoryRead(read, "99", 1000), false);
  assert.equal(isStoryRead(read, "", 1000), false);
});

test("markStoryRead actualiza la hora ante un giro posterior y respeta el reloj atrasado", () => {
  const read = { "7": 1000 };
  const updated = markStoryRead(read, 7, 1500, 2000);
  assert.deepEqual(updated, { "7": 2000 });
  assert.equal(markStoryRead(updated, "7", 3000, 2000), updated);
  assert.deepEqual(markStoryRead({}, "8", 500, 2000), { "8": 2000 });
});

test("el observador vuelve a marcar una caja con data-turn posterior cuando se ve entera", () => {
  const storage = memoryStorage();
  storage.setItem(READ_STORAGE_KEY, JSON.stringify({ read: { "7": 1000 } }));
  const win = fakeWindow();
  const doc = fakeDoc();
  const tracker = createReadTracker({ storage, doc, win, now: () => 1500 });
  const element = {
    dataset: { story: "7", turn: "2000" },
    rect: { top: 850, bottom: 1200 },
    matches(selector) {
      return selector === "[data-story]";
    },
    getBoundingClientRect() {
      return this.rect;
    },
  };
  const container = {
    querySelectorAll(selector) {
      return selector === "[data-story]" ? [element] : [];
    },
  };

  tracker.observe(container);
  assert.equal(tracker.isRead("7", 2000), false);
  assert.deepEqual(loadReadState(storage), { "7": 1000 });

  element.rect = { top: 100, bottom: 700 };
  win.dispatch("scroll");
  assert.equal(tracker.isRead("7", 2000), true);
  assert.deepEqual(loadReadState(storage), { "7": 2000 });
  tracker.stop();
});

test("el registro guardado con el formato actual se lee igual y se vuelve a guardar igual", () => {
  const storage = memoryStorage();
  const saved = { "7": 1000, "12": 2000 };
  saveReadState(saved, storage);
  assert.equal(storage.getItem(READ_STORAGE_KEY), JSON.stringify({ read: saved }));
  const loaded = loadReadState(storage);
  assert.deepEqual(loaded, saved);
  saveReadState(loaded, storage);
  assert.equal(storage.getItem(READ_STORAGE_KEY), JSON.stringify({ read: saved }));
});

test("forget olvida lo leído en memoria y en el navegador", () => {
  const storage = memoryStorage();
  saveReadState({ "7": 1000 }, storage);
  const tracker = createReadTracker({ storage, doc: null, win: null });
  assert.equal(tracker.isRead("7"), true);
  tracker.forget();
  assert.equal(tracker.isRead("7"), false);
  assert.equal(storage.getItem(READ_STORAGE_KEY), null);
  tracker.stop();
});

test("si otra pestaña borra lo leído, esta también lo olvida", () => {
  const storage = memoryStorage();
  saveReadState({ "7": 1000 }, storage);
  const listeners = {};
  const win = {
    addEventListener: (type, listener) => { listeners[type] = listener; },
    removeEventListener: (type) => { delete listeners[type]; },
  };
  const tracker = createReadTracker({ storage, doc: null, win });
  listeners.storage({ key: READ_STORAGE_KEY, newValue: '{"read":{}}' });
  assert.equal(tracker.isRead("7"), true);
  listeners.storage({ key: READ_STORAGE_KEY, newValue: null });
  assert.equal(tracker.isRead("7"), false);
  tracker.stop();
  assert.equal(listeners.storage, undefined);
});
