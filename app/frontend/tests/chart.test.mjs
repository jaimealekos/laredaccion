import test from "node:test";
import assert from "node:assert/strict";

import { accountBarColor, chartScale, renderBarChart } from "../js/chart.js";

function isNice(value) {
  if (value === 0) return true;
  const magnitude = 10 ** Math.floor(Math.log10(value));
  const normalized = value / magnitude;
  return [1, 2, 5, 10].includes(Number(normalized.toFixed(6)));
}

test("chartScale devuelve tres marcas redondeadas y equiespaciadas", () => {
  const scale = chartScale([0.0213, 0.04, 0.01]);

  assert.equal(scale.ticks.length, 3);
  assert.equal(scale.ticks[0], 0);
  assert.equal(scale.max, scale.ticks[2]);
  assert.ok(scale.max >= 0.04);
  assert.ok(Math.abs(scale.ticks[1] * 2 - scale.ticks[2]) < 1e-9);
  assert.ok(isNice(scale.ticks[1]));
});

test("chartScale redondea hacia arriba valores grandes", () => {
  assert.deepEqual(chartScale([7]), { max: 10, ticks: [0, 5, 10] });
  assert.deepEqual(chartScale([2]), { max: 2, ticks: [0, 1, 2] });
});

test("chartScale sin valores positivos no divide por cero", () => {
  assert.deepEqual(chartScale([0, 0, 0]), { max: 0, ticks: [0] });
  assert.deepEqual(chartScale([]), { max: 0, ticks: [0] });
  assert.deepEqual(chartScale([-2, 0]), { max: 0, ticks: [0] });
});

test("renderBarChart con máximo cero dibuja una sola marca", () => {
  const svg = renderBarChart({
    bars: [],
    scale: { max: 0, ticks: [0] },
    ariaLabel: "Sin consumo",
    formatTick: (value) => String(value),
  });

  assert.equal((svg.match(/<line /g) ?? []).length, 1);
  assert.match(svg, /role="img"/);
  assert.match(svg, /aria-label="Sin consumo"/);
});

test("chartScale ignora valores no finitos", () => {
  assert.deepEqual(chartScale([NaN, 2, Infinity, -3]), { max: 2, ticks: [0, 1, 2] });
});

test("accountBarColor usa verde por debajo del 70 %", () => {
  assert.equal(accountBarColor(0, "ok"), "ok");
  assert.equal(accountBarColor(69.9, "ok"), "ok");
});

test("accountBarColor usa ámbar del 70 al 89 %", () => {
  assert.equal(accountBarColor(70, "ok"), "warn");
  assert.equal(accountBarColor(89.9, "ok"), "warn");
});

test("accountBarColor usa rojo desde el 90 % o si el estado no es ok", () => {
  assert.equal(accountBarColor(90, "ok"), "error");
  assert.equal(accountBarColor(100, "ok"), "error");
  assert.equal(accountBarColor(12, "warn"), "error");
  assert.equal(accountBarColor(12, "expired"), "error");
});

test("renderBarChart pone el aviso en data-tip (instantáneo), no en <title>", () => {
  const svg = renderBarChart({
    bars: [{ value: 0.02, title: "3 dic: 0,02 $ & más", xLabel: "3" }, { value: 0, title: "4 dic", xLabel: "4" }],
    scale: chartScale([0.02]),
    ariaLabel: "Prueba",
  });
  assert.ok(!svg.includes("<title>"));
  assert.match(svg, /data-tip="3 dic: 0,02 \$ &amp; más"/);
  assert.equal((svg.match(/class="chart-hit"/g) || []).length, 2);
});
