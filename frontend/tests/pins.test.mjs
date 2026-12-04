import test from "node:test";
import assert from "node:assert/strict";

import { isPinned, togglePinned } from "../js/pins.js";

test("togglePinned fija, sustituye y cierra con el mismo objetivo", () => {
  assert.equal(togglePinned(null, "a"), "a");
  assert.equal(togglePinned("a", "b"), "b");
  assert.equal(togglePinned("a", "a"), null);
});

test("isPinned solo es cierto para el aviso fijado", () => {
  assert.equal(isPinned("a", "a"), true);
  assert.equal(isPinned("a", "b"), false);
  assert.equal(isPinned(null, "a"), false);
});
