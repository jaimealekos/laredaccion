import test from "node:test";
import assert from "node:assert/strict";

import {
  accountRole,
  accountState,
  inviteDate,
  passwordProblem,
} from "../js/accounts.js";

test("accountState distingue activa, invitación pendiente y sin invitación", () => {
  assert.deepEqual(accountState({ active: true }), { kind: "active", text: "Activa" });
  assert.deepEqual(accountState({ active: false }), {
    kind: "none",
    text: "Sin invitación vigente",
  });

  const pending = accountState({
    active: false,
    invite_expires: "2026-12-10T10:00:00Z",
  });
  assert.equal(pending.kind, "invite");
  assert.match(pending.text, /^Invitación pendiente hasta /);
  assert.match(pending.text, /10/);
});

test("accountRole marca al administrador", () => {
  assert.equal(accountRole({ is_admin: true }), "Administrador");
  assert.equal(accountRole({ is_admin: false }), "Usuario");
});

test("passwordProblem exige diez caracteres y que coincidan", () => {
  assert.equal(passwordProblem("corta", "corta"), "Necesita al menos 10 caracteres.");
  assert.equal(
    passwordProblem("contraseña-larga", "otra-distinta"),
    "No coincide con la contraseña nueva.",
  );
  assert.equal(passwordProblem("contraseña-larga", "contraseña-larga"), null);
});

test("inviteDate formatea la caducidad o devuelve vacío", () => {
  assert.match(inviteDate("2026-12-10T10:00:00Z"), /10/);
  assert.equal(inviteDate("no es una fecha"), "");
});
