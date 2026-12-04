import test from "node:test";
import assert from "node:assert/strict";

import { createTracker } from "../js/tracker.js";

function makeDoc() {
  const listeners = new Map();
  return {
    visibilityState: "visible",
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

function makeEnvironment() {
  const clock = { t: 0 };
  const observers = [];
  class FakeObserver {
    constructor(callback) {
      this.callback = callback;
      this.observed = new Set();
      observers.push(this);
    }

    observe(element) {
      this.observed.add(element);
    }

    unobserve(element) {
      this.observed.delete(element);
    }

    disconnect() {
      this.observed.clear();
    }
  }

  const doc = makeDoc();
  const fire = (entry) => {
    for (const observer of observers) observer.callback([entry]);
  };
  return {
    clock,
    doc,
    fire,
    now: () => clock.t,
    Observer: FakeObserver,
  };
}

test("una impresión visible 2 s se encola con ms ≈ 2000", () => {
  const env = makeEnvironment();
  const sent = [];
  const tracker = createTracker({
    send: (events) => sent.push(...events),
    now: env.now,
    Observer: env.Observer,
    doc: env.doc,
    flushEveryMs: 0,
  });

  const card = {};
  tracker.observe(card, 7);
  env.fire({ target: card, isIntersecting: true, intersectionRatio: 1 });

  env.clock.t = 2000;
  env.fire({ target: card, isIntersecting: false, intersectionRatio: 0 });
  tracker.flush();

  assert.equal(sent.length, 1);
  assert.equal(sent[0].article_id, 7);
  assert.equal(sent[0].type, "impression");
  assert.equal(sent[0].ms, 2000);
  tracker.stop();
});

test("una impresión de 100 ms no genera evento", () => {
  const env = makeEnvironment();
  const sent = [];
  const tracker = createTracker({
    send: (events) => sent.push(...events),
    now: env.now,
    Observer: env.Observer,
    doc: env.doc,
    flushEveryMs: 0,
  });

  const card = {};
  tracker.observe(card, 3);
  env.fire({ target: card, isIntersecting: true, intersectionRatio: 0.9 });

  env.clock.t = 100;
  env.fire({ target: card, isIntersecting: false, intersectionRatio: 0 });
  tracker.flush();

  assert.equal(sent.length, 0);
  tracker.stop();
});

test("solo se envía la impresión de mayor duración por artículo", () => {
  const env = makeEnvironment();
  const sent = [];
  const tracker = createTracker({
    send: (events) => sent.push(...events),
    now: env.now,
    Observer: env.Observer,
    doc: env.doc,
    flushEveryMs: 0,
  });

  const card = {};
  tracker.observe(card, 4);
  env.fire({ target: card, isIntersecting: true, intersectionRatio: 1 });
  env.clock.t = 2000;
  env.fire({ target: card, isIntersecting: false, intersectionRatio: 0 });

  env.clock.t = 2000;
  env.fire({ target: card, isIntersecting: true, intersectionRatio: 1 });
  env.clock.t = 5000;
  env.fire({ target: card, isIntersecting: false, intersectionRatio: 0 });

  tracker.flush();

  assert.equal(sent.length, 1);
  assert.equal(sent[0].type, "impression");
  assert.equal(sent[0].ms, 3000);
  tracker.stop();
});

test("opened, página oculta 90 s y visible producen open y return", () => {
  const env = makeEnvironment();
  const sent = [];
  const tracker = createTracker({
    send: (events) => sent.push(...events),
    now: env.now,
    Observer: env.Observer,
    doc: env.doc,
    flushEveryMs: 0,
  });

  tracker.opened(5);

  env.doc.visibilityState = "hidden";
  env.doc.dispatch("visibilitychange");
  env.clock.t = 90_000;
  env.doc.visibilityState = "visible";
  env.doc.dispatch("visibilitychange");

  tracker.flush();

  assert.deepEqual(
    sent.map((item) => item.type),
    ["open", "return"],
  );
  assert.equal(sent[0].article_id, 5);
  assert.equal(sent[1].article_id, 5);
  assert.equal(sent[1].ms, 90_000);
  tracker.stop();
});

test("un fallo de envío avisa por consola y reencola los eventos", () => {
  const env = makeEnvironment();
  const warnings = [];
  const originalWarn = console.warn;
  console.warn = (...args) => warnings.push(args);
  const tracker = createTracker({
    send: () => {
      throw new Error("sin red");
    },
    now: env.now,
    Observer: env.Observer,
    doc: env.doc,
    flushEveryMs: 0,
  });

  try {
    tracker.expanded(9);
    tracker.flush();

    assert.equal(warnings.length, 1);
    assert.match(String(warnings[0][0]), /eventos/);
    assert.equal(warnings[0][1].message, "sin red");
  } finally {
    console.warn = originalWarn;
    tracker.stop();
  }
});

test("si send falla los eventos siguen en cola para el siguiente flush", () => {
  const env = makeEnvironment();
  const sent = [];
  let attempts = 0;
  const originalWarn = console.warn;
  console.warn = () => {};
  const tracker = createTracker({
    send: (events) => {
      attempts += 1;
      if (attempts === 1) throw new Error("sin red");
      sent.push(...events);
    },
    now: env.now,
    Observer: env.Observer,
    doc: env.doc,
    flushEveryMs: 0,
  });

  try {
    tracker.expanded(9);
    tracker.flush();
    assert.equal(sent.length, 0);

    tracker.flush();
    assert.equal(sent.length, 1);
    assert.equal(sent[0].article_id, 9);
    assert.equal(sent[0].type, "expand");
  } finally {
    console.warn = originalWarn;
    tracker.stop();
  }
});
