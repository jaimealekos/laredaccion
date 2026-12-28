import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { cleanSummary, digestDayLabel, digestSections, stripSourceLists } from "../js/digest.js";

test("stripSourceLists quita una o varias listas y junta los nombres sin repetir", () => {
  const result = stripSourceLists(
    "Génova acelera (8 medios: ABC, El País); el PP negocia con Vox (2 medios: ABC, Marca).",
  );
  assert.equal(result.text, "Génova acelera; el PP negocia con Vox.");
  assert.deepEqual(result.names, ["ABC", "El País", "Marca"]);
});

test("stripSourceLists acepta «1 medio» y textos sin lista", () => {
  assert.deepEqual(stripSourceLists("Gana el Madrid (1 medio: Marca)"), {
    text: "Gana el Madrid",
    names: ["Marca"],
  });
  assert.deepEqual(stripSourceLists("Sin lista"), { text: "Sin lista", names: [] });
  assert.deepEqual(stripSourceLists(null), { text: "", names: [] });
});

test("stripSourceLists quita el recuento solo y la lista tras el recuento", () => {
  assert.deepEqual(
    stripSourceLists(
      "El Bernabéu supera el test del ruido (12 medios).",
    ),
    { text: "El Bernabéu supera el test del ruido.", names: [] },
  );
  assert.deepEqual(
    stripSourceLists(
      "El último tabú de Alemania, según analizan 13 medios (El Mundo, infoLibre y ABC).",
    ),
    {
      text: "El último tabú de Alemania, según analizan 13 medios.",
      names: ["El Mundo", "infoLibre", "ABC"],
    },
  );
  assert.deepEqual(stripSourceLists("Habla el PP (PP) de Madrid"), {
    text: "Habla el PP (PP) de Madrid",
    names: [],
  });
});

test("digestSections usa el detalle con titulares cuando existe", () => {
  const sections = digestSections({
    text: "ignorado",
    detail: [
      {
        title: null,
        items: [
          {
            text: "Dimite Sánchez (2 medios: ABC, El País).",
            articles: [
              { source_name: "ABC", title: "Sánchez se va", url: "https://abc.es/1", summary: "Entradilla" },
              { source_name: "El País", title: "Dimisión", url: "https://elpais.com/1", summary: null },
            ],
          },
        ],
      },
      { title: "Para ti", items: [] },
    ],
  });
  assert.equal(sections.length, 1);
  assert.equal(sections[0].items[0].text, "Dimite Sánchez.");
  assert.deepEqual(sections[0].items[0].sources[1], {
    name: "El País",
    title: "Dimisión",
    url: "https://elpais.com/1",
    summary: "",
  });
});

test("digestSections añade storyId entero positivo o null en el detalle", () => {
  const sections = digestSections({
    detail: [
      {
        title: null,
        items: [
          { text: "Con historia", story_id: 42, articles: [] },
          { text: "Cero", story_id: 0, articles: [] },
          { text: "Negativo", story_id: -3, articles: [] },
          { text: "Texto", story_id: "42", articles: [] },
          { text: "Decimal", story_id: 1.5, articles: [] },
          { text: "Antiguo", articles: [] },
        ],
      },
    ],
  });
  assert.deepEqual(
    sections[0].items.map((item) => item.storyId),
    [42, null, null, null, null, null],
  );
});

test("digestSections sin detalle deja storyId null en los puntos del markdown", () => {
  const sections = digestSections({ text: "- Uno (2 medios: ABC, Marca).\n- Dos" });

  assert.deepEqual(
    sections[0].items.map((item) => item.storyId),
    [null, null],
  );
});

test("app.js enlaza el texto del resumen solo cuando el punto trae storyId", () => {
  const appSource = readFileSync(
    new URL("../js/app.js", import.meta.url),
    "utf8",
  );
  const helper = /function digestTextHtml\(item\)[\s\S]*?\n\}/.exec(appSource)?.[0] ?? "";
  assert.ok(helper, "falta digestTextHtml");
  assert.match(helper, /if \(item\.storyId\)/);
  assert.match(helper, /class="digest-link"/);
  assert.match(helper, /href="#\/historia\/\$\{encodeURIComponent\(String\(item\.storyId\)\)\}"/);
  assert.equal((appSource.match(/\$\{digestTextHtml\(item\)\}/g) ?? []).length >= 2, true);
});

test("digestSections sin detalle lee el markdown: secciones y nombres citados", () => {
  const sections = digestSections({
    text: "- Uno (2 medios: ABC, Marca).\n- Dos\n\n### Para ti\n- Tres (1 medio: AS)",
  });
  assert.equal(sections.length, 2);
  assert.equal(sections[0].title, null);
  assert.deepEqual(sections[0].items[0].sources.map((s) => s.name), ["ABC", "Marca"]);
  assert.equal(sections[0].items[1].sources.length, 0);
  assert.equal(sections[1].title, "Para ti");
  assert.equal(sections[1].items[0].text, "Tres");
});

test("digestSections sin resumen da lista vacía", () => {
  assert.deepEqual(digestSections(null), []);
});

test("digestDayLabel da el día del resumen archivado", () => {
  assert.equal(digestDayLabel("2026-12-03"), "jueves, 3 de diciembre");
  assert.equal(digestDayLabel("2026-12-01"), "martes, 1 de diciembre");
  assert.equal(digestDayLabel("mal"), "");
  assert.equal(digestDayLabel(null), "");
});

test("cleanSummary quita la coletilla del RSS y la entradilla que repite el titular", () => {
  assert.equal(
    cleanSummary("Aún sin fecha The post Armengol, en campaña appeared first on Artículo 14 .", "Armengol, en campaña"),
    "Aún sin fecha",
  );
  assert.equal(cleanSummary("Muere Clint Eastwood, a los 96 años.", "Muere Clint Eastwood a los 96 años"), "");
  assert.equal(cleanSummary("Muere en su rancho.", "Muere Clint Eastwood"), "Muere en su rancho.");
  assert.equal(cleanSummary(null, "Titular"), "");
});
