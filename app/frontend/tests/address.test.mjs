import test from "node:test";
import assert from "node:assert/strict";

import { canonicalAddress, currentHash } from "../js/address.js";

test("currentHash prefiere el hash y, sin él, lee la ruta de la noticia", () => {
  assert.equal(currentHash({ hash: "#/v/general", pathname: "/historia/7" }), "#/v/general");
  assert.equal(currentHash({ hash: "", pathname: "/historia/7" }), "#/historia/7");
  assert.equal(currentHash({ hash: "", pathname: "/historia/7/" }), "#/historia/7");
  assert.equal(currentHash({ hash: "", pathname: "/historia/abc" }), "");
  assert.equal(currentHash({ hash: "", pathname: "/" }), "");
  assert.equal(currentHash(undefined), "");
});

test("canonicalAddress da ruta propia solo a la noticia y conserva el resto con hash", () => {
  assert.equal(canonicalAddress("#/historia/7"), "/historia/7");
  assert.equal(canonicalAddress("#/historia/7/"), "/#/historia/7/");
  assert.equal(canonicalAddress("#/historia/a"), "/#/historia/a");
  assert.equal(canonicalAddress("#/v/general"), "/#/v/general");
  assert.equal(canonicalAddress("#/buscar?q=huelga%20general"), "/#/buscar?q=huelga%20general");
  assert.equal(canonicalAddress(""), "/");
});

test("ida y vuelta entre hash interno y dirección canónica", () => {
  for (const hash of [
    "#/historia/7",
    "#/v/general",
    "#/v/nacional",
    "#/buscar?q=huelga%20general",
    "#/resumen",
  ]) {
    const canonical = canonicalAddress(hash);
    const location = canonical.startsWith("/historia/")
      ? { pathname: canonical, hash: "" }
      : { pathname: "/", hash: canonical.slice(1) };
    assert.equal(currentHash(location), hash);
  }
});
