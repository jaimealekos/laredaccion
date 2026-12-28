import test from "node:test";
import assert from "node:assert/strict";

import { STOPWORDS, titleKeywords } from "../js/keywords.js";

function pair(titleA, titleB) {
  return [
    { source: "A", title: titleA },
    { source: "B", title: titleB },
  ];
}

test("STOPWORDS es una lista con palabras vacías corrientes", () => {
  assert.ok(Array.isArray(STOPWORDS));
  assert.ok(STOPWORDS.includes("de"));
  assert.ok(STOPWORDS.includes("hoy"));
  assert.ok(STOPWORDS.includes("dice"));
});

test("pliega el plural simple y conserva la forma más repetida", () => {
  const result = titleKeywords(
    pair("Gran beso en el pleno", "Beso, besos y más besos en el pleno"),
  );
  const beso = result.find((item) => item.label.startsWith("beso"));
  assert.ok(beso);
  assert.deepEqual(beso.sources, ["A", "B"]);
  assert.equal(beso.label, "besos");
});

test("no pliega palabras de 4 letras o menos ni acabadas en is, us o ss", () => {
  assert.deepEqual(
    titleKeywords(pair("Pie", "Pies")).filter((item) => /^pie/i.test(item.label)),
    [],
  );
  assert.ok(
    titleKeywords(pair("Crisis en el país", "Crisis en el país")).some(
      (item) => item.label === "crisis",
    ),
  );
  assert.deepEqual(
    titleKeywords(pair("Crisis en el país", "Crisi en el país")).filter(
      (item) => /^cris/i.test(item.label),
    ),
    [],
  );
  assert.deepEqual(
    titleKeywords(pair("Virus raro", "Viru raro")).filter(
      (item) => /^viru/i.test(item.label),
    ),
    [],
  );
  assert.deepEqual(
    titleKeywords(pair("Gross raro", "Gros raro")).filter(
      (item) => /^gros/i.test(item.label),
    ),
    [],
  );
});

test("quita tildes pero conserva la ñ", () => {
  const conTilde = titleKeywords(
    pair("La canción de la niñera", "La cancion de la niñera"),
  );
  assert.ok(conTilde.some((item) => item.label === "canción de la niñera"));
  const sinEnie = titleKeywords(pair("La niña llora", "La nina llora"));
  assert.equal(sinEnie.some((item) => /niñ/i.test(item.label)), false);
});

test("descarta palabras vacías y numerales sueltos", () => {
  const result = titleKeywords(
    pair("La última hora de hoy en el caso", "La última hora de hoy en el caso"),
  );
  assert.deepEqual(result, []);
  assert.deepEqual(titleKeywords(pair("Uno dos tres", "Uno dos tres")), []);
});

test("un número solo vale con su unidad", () => {
  assert.deepEqual(titleKeywords(pair("10.800", "10.800")), []);
  const euros = titleKeywords(
    pair("Cuesta 10.800 euros", "Sube 10.800 euros"),
  );
  assert.ok(euros.some((item) => item.label === "10.800 euros"));
  const millones = titleKeywords(
    pair("Son 41,4 millones", "Cuestan 41,4 millones"),
  );
  assert.ok(millones.some((item) => item.label === "41,4 millones"));
  const porcentaje = titleKeywords(pair("Sube un 50%", "Baja un 50%"));
  assert.ok(porcentaje.some((item) => item.label === "50%"));
  assert.deepEqual(titleKeywords(pair("3-1", "3-1")), []);
});

test("la puntuación corta frases y ningún grupo la cruza", () => {
  const result = titleKeywords(
    pair("Madrid: seguridad", "Madrid seguridad"),
  );
  assert.equal(result.some((item) => item.label === "madrid seguridad"), false);
  const separado = titleKeywords(
    pair("Seguridad: ciudadana", "Seguridad ciudadana"),
  );
  assert.ok(separado.some((item) => item.label === "seguridad"));
  assert.ok(separado.some((item) => item.label === "ciudadana"));
  assert.equal(
    separado.some((item) => item.label === "seguridad ciudadana"),
    false,
  );
});

test("admite de, del y de la dentro del grupo", () => {
  assert.ok(
    titleKeywords(
      pair("Alerta por violencia de género", "Hablan de violencia de género"),
    ).some((item) => item.label === "violencia de género"),
  );
  assert.ok(
    titleKeywords(
      pair("El presidente del Gobierno habla", "Comparece el presidente del Gobierno"),
    ).some((item) => item.label === "presidente del Gobierno"),
  );
  assert.ok(
    titleKeywords(
      pair("La reforma de la ley avanza", "Apoyan la reforma de la ley"),
    ).some((item) => item.label === "reforma de la ley"),
  );
});

test("admite no y sin al principio seguidos de palabra con contenido", () => {
  const result = titleKeywords(
    pair("El beso no consentido", "Habla del beso no consentido"),
  );
  assert.ok(result.some((item) => item.label === "no consentido"));
  const sin = titleKeywords(
    pair("Acuerdo sin consenso", "Hablan de acuerdo sin consenso"),
  );
  assert.ok(sin.some((item) => item.label === "sin consenso"));
});

test("descarta candidatas con palabras de entities", () => {
  const result = titleKeywords(
    pair("Luis Rubiales y la condena firme", "Luis Rubiales y la condena firme"),
    ["Luis Rubiales"],
  );
  assert.equal(result.some((item) => /luis|rubiales/i.test(item.label)), false);
  assert.ok(result.some((item) => item.label.startsWith("condena")));
});

test("exige dos medios y con cuatro o más descarta lo que usan todos", () => {
  assert.deepEqual(
    titleKeywords([{ source: "A", title: "Terremoto en Granada" }]),
    [],
  );
  const tres = titleKeywords([
    { source: "A", title: "Terremoto en Granada" },
    { source: "B", title: "Terremoto en Granada" },
    { source: "C", title: "Terremoto en Granada" },
  ]);
  assert.ok(tres.some((item) => item.label === "terremoto"));
  const cuatro = titleKeywords([
    { source: "A", title: "Terremoto en Granada" },
    { source: "B", title: "Terremoto en Granada" },
    { source: "C", title: "Terremoto en Granada" },
    { source: "D", title: "Terremoto en Granada" },
  ]);
  assert.deepEqual(cuatro, []);
  const tresDeCuatro = titleKeywords([
    { source: "A", title: "Terremoto en Granada" },
    { source: "B", title: "Terremoto en Granada" },
    { source: "C", title: "Terremoto en Granada" },
    { source: "D", title: "Otra noticia distinta" },
  ]);
  assert.ok(
    tresDeCuatro.some(
      (item) => item.label === "terremoto" && item.sources.length === 3,
    ),
  );
});

test("elección voraz: puntuación, desempate por medios y descarte de palabras compartidas", () => {
  const result = titleKeywords([
    { source: "A", title: "Plan de vivienda" },
    { source: "B", title: "Plan de vivienda" },
    { source: "C", title: "Vivienda digna" },
  ]);
  assert.equal(result[0].label, "vivienda");
  assert.deepEqual(result[0].sources, ["A", "B", "C"]);
  assert.equal(result.some((item) => item.label === "plan de vivienda"), false);
});

test("desempata por orden alfabético y respeta limit y orden de fuentes", () => {
  const result = titleKeywords([
    { source: "B", title: "El Alfa y el Beta" },
    { source: "A", title: "El Alfa y el Beta" },
  ]);
  assert.deepEqual(
    result.map((item) => item.label),
    ["Alfa", "Beta"],
  );
  assert.deepEqual(result[0].sources, ["B", "A"]);
  assert.equal(titleKeywords([{ source: "A", title: "Beso" }, { source: "B", title: "Beso" }], [], 1).length, 1);
  assert.deepEqual(titleKeywords([{ source: "A", title: "Beso" }, { source: "B", title: "Beso" }], [], 0), []);
});

test("mayúsculas en mitad de frase conservan nombres propios y siglas", () => {
  const result = titleKeywords(
    pair("El Supremo y el PP confirman el beso", "El Supremo y el PP confirman el beso"),
  );
  assert.ok(result.some((item) => item.label === "Supremo"));
  assert.ok(result.some((item) => item.label === "PP"));
  assert.ok(result.some((item) => item.label === "beso"));
  assert.equal(result.some((item) => item.label === "supremo"), false);
});

test("ordena el resultado por número de medios de más a menos", () => {
  const result = titleKeywords([
    { source: "A", title: "Gobierno y energía" },
    { source: "B", title: "Gobierno y energía" },
    { source: "C", title: "Gobierno y agua" },
  ]);
  assert.ok(result.length >= 2);
  assert.equal(result[0].sources.length, 3);
  assert.ok(result[1].sources.length <= result[0].sources.length);
});

test("«10.800€» cuenta como «10.800 euros»", () => {
  const words = titleKeywords([
    { source: "A", title: "Multa de 10.800€ a Rubiales" },
    { source: "B", title: "Pagará 10.800 euros" },
    { source: "C", title: "Sin castigo" },
  ]);
  assert.deepEqual(words, [{ label: "10.800 euros", sources: ["A", "B"] }]);
});

test("descarta la variante de un nombre y no repite familias de palabras", () => {
  const words = titleKeywords(
    [
      { source: "A", title: "El beso a Jenni se dejó sentir" },
      { source: "B", title: "El beso a Jenni se dejó sentir" },
      { source: "C", title: "El beso a Jenni, sentido" },
      { source: "D", title: "Muy sentido" },
    ],
    ["Jennifer Hermoso"],
  );
  assert.deepEqual(words.map((word) => word.label), ["beso", "sentido"]);
});

test("ni el número sin unidad ni la unidad sin número salen solos", () => {
  const words = titleKeywords([
    { source: "A", title: "Bruselas abona 21.300 millones" },
    { source: "B", title: "Llegan 21.300 millones" },
    { source: "C", title: "Llegan 800 millones" },
    { source: "D", title: "Otros 900 millones" },
  ]);
  assert.deepEqual(words, [{ label: "21.300 millones", sources: ["A", "B"] }]);
});
