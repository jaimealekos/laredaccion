import test from "node:test";
import assert from "node:assert/strict";

import {
  aiKindLabel,
  attemptTip,
  correctToggleText,
  durationText,
  hourOfDay,
  hourText,
  lastCycleText,
  levelText,
  monitorUpdatedMarkup,
  percentText,
  renderHourlyBars,
  renderTimeline,
  showCorrectByDefault,
  sizeText,
  timelineStatus,
  timelineSummary,
  visibleSources,
} from "../js/monitor.js";

function localIso(hour, minute = 0) {
  return new Date(2026, 11, 5, hour, minute, 0).toISOString();
}

function hourlyDay() {
  return Array.from({ length: 24 }, (_, index) => ({
    hour: localIso(index),
    new_articles: index + 1,
    ai_cost: index / 100,
    ai_calls: index,
    fetch_failures: index === 5 ? 2 : 0,
  }));
}

test("durationText formatea segundos, minutos y horas", () => {
  assert.equal(durationText(12.4), "12 s");
  assert.equal(durationText(0), "0 s");
  assert.equal(durationText(59.6), "1 min");
  assert.equal(durationText(90), "1 min 30 s");
  assert.equal(durationText(3600), "1 h");
  assert.equal(durationText(3665), "1 h 1 min");
  assert.equal(durationText(null), "0 s");
});

test("levelText da el texto accesible de cada nivel", () => {
  assert.equal(levelText("ok"), "Bien");
  assert.equal(levelText("warn"), "Aviso");
  assert.equal(levelText("error"), "Fallo");
  assert.equal(levelText("off"), "Apagado");
  assert.equal(levelText("otro"), "Desconocido");
});

test("timelineStatus distingue correcto, sin titulares y fallido", () => {
  assert.equal(timelineStatus({ ok: true, items: 5 }), "ok");
  assert.equal(timelineStatus({ ok: true, items: 0 }), "warn");
  assert.equal(timelineStatus({ ok: false, items: 0 }), "error");
  assert.equal(timelineStatus(null), "error");
});

test("timelineSummary cuenta intentos y fallidos con singular", () => {
  assert.deepEqual(timelineSummary([{ ok: true }, { ok: false }, { ok: true }]), {
    attempts: 3,
    failed: 1,
    label: "3 intentos, 1 fallido",
  });
  assert.equal(timelineSummary([{ ok: false }]).label, "1 intento, 1 fallido");
  assert.equal(timelineSummary([]).label, "0 intentos, 0 fallidos");
});

test("renderTimeline pinta una celda por intento con su aviso y aria-label", () => {
  const timeline = [
    { ts: "2026-12-05T10:00:00+01:00", ok: true, items: 64 },
    { ts: "2026-12-05T11:00:00+01:00", ok: true, items: 0 },
    { ts: "2026-12-05T12:00:00+01:00", ok: false, items: 0, error: "timeout" },
  ];
  const html = renderTimeline(timeline);

  assert.match(html, /aria-label="3 intentos, 1 fallido"/);
  assert.equal((html.match(/class="monitor-cell/g) ?? []).length, 3);
  assert.equal((html.match(/is-ok/g) ?? []).length, 1);
  assert.equal((html.match(/is-warn/g) ?? []).length, 1);
  assert.equal((html.match(/is-error/g) ?? []).length, 1);
  assert.match(html, /data-tip="[^"]*64 titulares"/);
  assert.match(html, /data-tip="[^"]*fallo · timeout"/);
  assert.equal(html.includes("<title>"), false);
});

test("renderTimeline marca las celdas que llegaron por proxy", () => {
  const timeline = [
    { ts: localIso(10), ok: true, items: 3, proxy: true },
    { ts: localIso(11), ok: false, items: 0, error: "403", proxy: true },
    { ts: localIso(12), ok: true, items: 2 },
  ];
  const html = renderTimeline(timeline);

  assert.equal((html.match(/is-proxy/g) ?? []).length, 2);
  assert.match(html, /data-tip="[^"]*por proxy"/);
  assert.match(attemptTip(timeline[0]), /10:00 · correcto · 3 titulares · por proxy$/);
  assert.match(attemptTip(timeline[1]), /11:00 · fallo · 403 · por proxy$/);
  assert.doesNotMatch(attemptTip(timeline[2]), /por proxy/);
});

test("attemptTip resume hora, resultado, titulares y error", () => {
  const late = localIso(14);
  assert.match(attemptTip({ ts: late, ok: true, items: 1 }), /14:00 · correcto · 1 titular$/);
  assert.match(attemptTip({ ts: late, ok: true, items: 0 }), /14:00 · correcto sin titulares$/);
  assert.match(attemptTip({ ts: late, ok: false, error: "caído" }), /14:00 · fallo · caído$/);
  assert.equal(attemptTip(null), "");
});

test("showCorrectByDefault despliega con 25 medios en verde o menos", () => {
  const many = Array.from({ length: 25 }, () => ({ level: "ok" }));
  const more = Array.from({ length: 26 }, () => ({ level: "ok" }));
  assert.equal(showCorrectByDefault(many), true);
  assert.equal(showCorrectByDefault(more), false);
  assert.equal(showCorrectByDefault([{ level: "error" }]), true);
});

test("visibleSources conserva el orden del servidor al plegar", () => {
  const sources = [
    { id: "a", level: "ok" },
    { id: "b", level: "error" },
    { id: "c", level: "ok" },
    { id: "d", level: "off" },
  ];
  assert.deepEqual(
    visibleSources(sources, false).map((source) => source.id),
    ["b", "d"],
  );
  assert.deepEqual(
    visibleSources(sources, true).map((source) => source.id),
    ["a", "b", "c", "d"],
  );
});

test("correctToggleText alterna entre mostrar y ocultar", () => {
  assert.equal(correctToggleText(5, false), "Mostrar los 5 correctos");
  assert.equal(correctToggleText(5, true), "Ocultar los 5 correctos");
});

test("hourOfDay y hourText leen la hora local del navegador", () => {
  assert.equal(hourOfDay(localIso(0)), 0);
  assert.equal(hourOfDay(localIso(14)), 14);
  assert.equal(hourOfDay("no es fecha"), null);
  assert.equal(hourText(localIso(14)), "14:00");
  assert.equal(hourText(null), "");
});

test("renderHourlyBars pinta 24 barras, horas 0/6/12/18 y marca de fallos", () => {
  const svg = renderHourlyBars(hourlyDay(), {
    key: "new_articles",
    formatValue: (value) => `${value} nuevos`,
    extraTip: (hour) => (hour.fetch_failures ? ` · ${hour.fetch_failures} fallos` : ""),
    ariaLabel: "Artículos & nuevos",
  });

  assert.equal((svg.match(/class="chart-bar"/g) ?? []).length, 24);
  assert.equal((svg.match(/height="3"/g) ?? []).length, 1);
  assert.match(svg, />0<\/text>/);
  assert.match(svg, />6<\/text>/);
  assert.match(svg, />12<\/text>/);
  assert.match(svg, />18<\/text>/);
  assert.match(svg, /data-tip="[^"]*2 fallos"/);
  assert.match(svg, /aria-label="Artículos &amp; nuevos"/);
  assert.equal(svg.includes("<title>"), false);
  assert.match(svg, /fill="var\(--c-text-2\)"/);
  assert.equal(svg.includes("var(--c-accent)"), false);
  assert.match(svg, /viewBox="0 0 720 180"/);
  assert.match(svg, /width="100%"/);
  assert.match(svg, /text-anchor="start"/);
});

test("renderHourlyBars con todo a cero muestra el texto y no el gráfico", () => {
  const empty = Array.from({ length: 24 }, () => ({ new_articles: 0, ai_cost: 0 }));
  const svg = renderHourlyBars(empty, {
    key: "ai_cost",
    formatValue: String,
    emptyText: "Sin gasto de IA en 24 h",
  });
  assert.equal(svg.includes("<svg"), false);
  assert.match(svg, /Sin gasto de IA en 24 h/);

  const none = renderHourlyBars([], {
    key: "new_articles",
    formatValue: String,
    emptyText: "Sin artículos nuevos en 24 h",
  });
  assert.equal(none.includes("<svg"), false);
  assert.match(none, /Sin artículos nuevos en 24 h/);
});

test("lastCycleText da la cifra grande y su meta", () => {
  const now = Date.parse("2026-12-05T12:10:00Z");
  assert.deepEqual(lastCycleText({}, now), { value: "—", meta: "" });
  assert.deepEqual(
    lastCycleText(
      {
        last_cycle_at: new Date(now - 3 * 60_000).toISOString(),
        last_cycle_duration_s: 9,
        cadence_min: 10,
      },
      now,
    ),
    { value: "hace 3 min", meta: "duró 9 s · cada 10 min" },
  );
  assert.equal(
    lastCycleText({ last_cycle_at: new Date(now - 1_000).toISOString() }, now).value,
    "ahora",
  );
  assert.equal(
    lastCycleText({ last_cycle_at: new Date(now - 2 * 3_600_000).toISOString() }, now)
      .value,
    "hace 2 h",
  );
});

test("percentText y sizeText pintan un guion cuando no hay dato", () => {
  assert.equal(percentText(null), "—");
  assert.equal(percentText(undefined), "—");
  assert.equal(percentText(100), "100 %");
  assert.equal(sizeText(null), "—");
  assert.equal(sizeText(undefined), "—");
  assert.equal(sizeText(261.3), "261,3 MB");
});

test("monitorUpdatedMarkup añade el aviso de desconexión", () => {
  const now = Date.parse("2026-12-05T12:00:00Z");
  const iso = new Date(now - 3 * 60_000).toISOString();
  assert.match(monitorUpdatedMarkup(iso, now), /actualizado hace 3 min/);
  assert.equal(monitorUpdatedMarkup(iso, now).includes("monitor-offline"), false);
  const offline = monitorUpdatedMarkup(iso, now, true);
  assert.match(offline, /sin conexión/);
  assert.match(offline, /class="monitor-offline"/);
});

test("aiKindLabel traduce los tipos conocidos y deja los demás", () => {
  assert.equal(aiKindLabel("tag"), "Etiquetado");
  assert.equal(aiKindLabel("embed"), "Vectores de artículos");
  assert.equal(aiKindLabel("cluster"), "Agrupado");
  assert.equal(aiKindLabel("merge"), "Fusión de duplicados");
  assert.equal(aiKindLabel("view_match"), "Vistas: emparejamiento");
  assert.equal(aiKindLabel("view_embed"), "Vistas: creación");
  assert.equal(aiKindLabel("profile"), "Perfil de interés");
  assert.equal(aiKindLabel("digest"), "Resumen diario");
  assert.equal(aiKindLabel("redaccion"), "Redacción propia");
  assert.equal(aiKindLabel("otro"), "otro");
  assert.equal(aiKindLabel(null), "");
});
