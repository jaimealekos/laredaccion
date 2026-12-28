import test from "node:test";
import assert from "node:assert/strict";

import { ADMIN_PAGES } from "../js/admin.js";
import { adminMenuItems } from "../js/adminmenu.js";

test("sin sesión no hay menú privado", () => {
  assert.deepEqual(adminMenuItems(null), []);
});

test("el administrador tiene Estado, todas las páginas de Administración y su cuenta", () => {
  const paths = adminMenuItems({ id: 1, is_admin: true }).map((item) => item.path);
  assert.deepEqual(paths, ["#/estado", ...ADMIN_PAGES.map((item) => item.path), "#/ajustes"]);
});

test("una cuenta sin permisos solo tiene su cuenta", () => {
  assert.deepEqual(adminMenuItems({ id: 2 }).map((item) => item.path), ["#/ajustes"]);
});
