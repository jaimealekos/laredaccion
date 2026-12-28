import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DESARROLLO_PROGRAMA, SINOPSIS_PROGRAMA } from "../js/program.js";

const readme = readFileSync(new URL("../../../README.md", import.meta.url), "utf8");

function readmeText(mark) {
  const block = readme.match(new RegExp(`<!-- ${mark} -->([\\s\\S]*?)<!-- /${mark} -->`))[1];
  return block.replaceAll("<br><br>", ". ").replace(/<br>|&nbsp;|\s+/g, " ").replace(/ +/g, " ").trim();
}

test("la sinopsis y el desarrollo son los mismos que en el README", () => {
  assert.equal(SINOPSIS_PROGRAMA, readmeText("SINOPSIS_PROGRAMA"));
  // En el README cada frase es un bloque sin punto final.
  assert.equal(DESARROLLO_PROGRAMA, `${readmeText("DESARROLLO_PROGRAMA")}.`);
});

test("la sinopsis y el desarrollo respetan los máximos del manual de estilo", () => {
  assert.ok(SINOPSIS_PROGRAMA.length <= 80);
  assert.ok(DESARROLLO_PROGRAMA.length <= 350);
});
