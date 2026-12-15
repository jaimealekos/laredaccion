import test from "node:test";
import assert from "node:assert/strict";

import {
  apiExamples,
  approvalNote,
  requestProblem,
  sortClients,
  statusLabel,
} from "../js/publicapi.js";

test("requestProblem acepta los límites del contrato", () => {
  assert.equal(
    requestProblem({
      name: "Ana",
      email: "ana@example.com",
      purpose: "Quiero probar el RSS en mi lector.",
    }),
    null,
  );
  assert.equal(
    requestProblem({
      name: "A".repeat(80),
      email: "ana@example.com",
      purpose: "x".repeat(1000),
    }),
    null,
  );
});

test("requestProblem señala nombre, correo y propósito inválidos", () => {
  assert.equal(
    requestProblem({ name: "A", email: "ana@example.com", purpose: "Diez letras" }).field,
    "name",
  );
  assert.equal(
    requestProblem({ name: "Ana", email: "ana.example.com", purpose: "Diez letras" }).field,
    "email",
  );
  assert.equal(
    requestProblem({ name: "Ana", email: "ana@example.com", purpose: "corta" }).field,
    "purpose",
  );
  assert.equal(
    requestProblem({ name: "Ana", email: "ana@example.com", purpose: "x".repeat(1001) }).field,
    "purpose",
  );
});

test("statusLabel traduce los cuatro estados", () => {
  assert.equal(statusLabel("pending"), "Pendiente");
  assert.equal(statusLabel("approved"), "Aprobada");
  assert.equal(statusLabel("rejected"), "Rechazada");
  assert.equal(statusLabel("revoked"), "Revocada");
  assert.equal(statusLabel("otro"), "otro");
});

test("apiExamples usa el origen y las rutas públicas", () => {
  assert.deepEqual(apiExamples("https://redaccion.example///"), {
    stories:
      'curl -H "X-API-Key: …" "https://redaccion.example/api/public/v1/stories?q=…"',
    rss: "https://redaccion.example/api/public/v1/rss?key=…",
  });
});

test("sortClients deja las pendientes arriba y las nuevas antes", () => {
  const items = [
    { id: 1, status: "approved", created_at: "2026-12-10T10:00:00+00:00" },
    { id: 2, status: "pending", created_at: "2026-12-09T10:00:00+00:00" },
    { id: 3, status: "pending", created_at: "2026-12-11T10:00:00+00:00" },
    { id: 4, status: "revoked", created_at: "2026-12-12T10:00:00+00:00" },
  ];
  assert.deepEqual(
    sortClients(items).map((item) => item.id),
    [3, 2, 4, 1],
  );
  assert.deepEqual(sortClients(null), []);
});

test("approvalNote añade el correo solo cuando se envió", () => {
  assert.equal(
    approvalNote(false),
    "Guárdala ahora: no se vuelve a mostrar.",
  );
  assert.equal(
    approvalNote(true),
    "Guárdala ahora: no se vuelve a mostrar. Enviada por correo.",
  );
});
