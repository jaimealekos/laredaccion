import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  embedIframeHtml,
  goalLines,
  loadVideoTeam,
  matchStatusLabel,
  parseVideoRoute,
  resolveVideoView,
  roundPlayerIframeHtml,
  roundPlayerUrl,
  saveVideoTeam,
  validExternalUrl,
  validVideoId,
  videoCompetitionHash,
  videoHtml,
  videoRoundHash,
  videoSkeletonHtml,
  videoTeamHash,
  videoTeamKey,
  videoThumbUrl,
  wireVideo,
} from "../js/video.js";

const VIDEO1 = "UguBsuIBthE";
const VIDEO2 = "abcdefghijk";
const LINK1 = "4Xh2J4SzQk8";
const NOW = Date.parse("2026-12-24T12:00:00+00:00");

const logo = (id) =>
  `https://a.espncdn.com/combiner/i?img=/i/teamlogos/soccer/500/${id}.png&h=80&w=80`;

function buildData(overrides = {}) {
  const teams = Array.from({ length: 20 }, (_, index) => {
    const id = String(index + 1);
    const name =
      index === 0
        ? "Athletic"
        : index === 1
          ? "Betis"
          : index === 2
            ? "Real Madrid"
            : index === 3
              ? "Sevilla"
              : `Equipo ${index + 1}`;
    return { id, name, logo: index < 2 ? logo(id) : null };
  });
  const standings = Array.from({ length: 20 }, (_, index) => ({
    rank: index + 1,
    team_id: String(index + 1),
    team: teams[index].name,
    logo: teams[index].logo,
    played: 18,
    wins: 17 - (index % 5),
    draws: index % 3,
    losses: index % 4,
    goals_for: 60 - index,
    goals_against: 18 + index,
    diff: 42 - index * 2,
    points: 51 - index * 2,
    note:
      index === 0
        ? "Champions League"
        : index === 1
          ? "Europa League"
        : index === 2
          ? "Conference League qualifying"
          : index === 17
            ? "Relegation"
            : index === 19
              ? "Classification"
              : null,
  }));
  const matches = [
    {
      id: "m1",
      round: 17,
      kickoff: "2026-12-21T20:00:00+00:00",
      time_valid: true,
      state: "post",
      status: "STATUS_FULL_TIME",
      home_id: "1",
      away_id: "2",
      home_score: 2,
      away_score: 1,
      goals: [
        { minute: "12'", player: "Lewandowski", side: "home", penalty: true, own: false },
        { minute: "55'", player: "Lewandowski", side: "home", penalty: false, own: false },
        { minute: "73'", player: "N. Tenaglia", side: "away", penalty: false, own: false },
        { minute: "88'", player: "R. Own", side: "away", penalty: false, own: true },
      ],
      embed_id: VIDEO1,
      link_id: LINK1,
      news: [
        { source_name: "Marca", title: "Crónica del Athletic", url: "https://www.marca.com/cronica" },
        { source_name: "AS", title: "El Betis cae", url: "https://as.com/cronica" },
      ],
    },
    {
      id: "m2",
      round: 17,
      kickoff: "2026-12-22T18:00:00+00:00",
      time_valid: true,
      state: "post",
      status: "STATUS_FULL_TIME",
      home_id: "3",
      away_id: "4",
      home_score: 3,
      away_score: 0,
      goals: [],
      embed_id: VIDEO2,
      link_id: null,
      news: [],
    },
    {
      id: "m3",
      round: 17,
      kickoff: "2026-12-23T18:00:00+00:00",
      time_valid: true,
      state: "post",
      status: "STATUS_FULL_TIME",
      home_id: "5",
      away_id: "6",
      home_score: 1,
      away_score: 0,
      goals: [],
      embed_id: null,
      link_id: "LinkOnly123",
      news: [],
    },
    {
      id: "m4",
      round: 16,
      kickoff: "2026-12-14T20:00:00+00:00",
      time_valid: true,
      state: "post",
      status: "STATUS_FULL_TIME",
      home_id: "1",
      away_id: "3",
      home_score: 1,
      away_score: 2,
      goals: [],
      embed_id: null,
      link_id: null,
      news: [],
    },
    {
      id: "m5",
      round: 16,
      kickoff: "2026-12-30T20:00:00+00:00",
      time_valid: false,
      state: "pre",
      status: "STATUS_SCHEDULED",
      home_id: "5",
      away_id: "6",
      home_score: null,
      away_score: null,
      goals: [],
      embed_id: null,
      link_id: null,
      news: [],
    },
    {
      id: "m6",
      round: null,
      kickoff: "2026-12-10T20:00:00+00:00",
      time_valid: true,
      state: "post",
      status: "STATUS_FULL_TIME",
      home_id: "2",
      away_id: "4",
      home_score: 1,
      away_score: 0,
      goals: [],
      embed_id: null,
      link_id: null,
      news: [],
    },
  ];
  const upcoming = Array.from({ length: 6 }, (_, index) => ({
    id: `u${index + 1}`,
    round: 18 + index,
    kickoff: `2027-01-${String(5 + index * 4).padStart(2, "0")}T20:00:00+00:00`,
    time_valid: true,
    state: "pre",
    status: "STATUS_SCHEDULED",
    home_id: "1",
    away_id: String(7 + index),
    home_score: null,
    away_score: null,
    goals: [],
    embed_id: null,
    link_id: null,
    news: [],
  }));
  return {
    id: "laliga",
    name: "La Liga",
    season: "2026-27",
    current_round: 17,
    embed_label: "DAZN",
    link_label: "LALIGA",
    teams,
    standings,
    matches: [...matches, ...upcoming],
    ...overrides,
  };
}

const competition = (id = "laliga", name = "La Liga") => ({ id, name });

function cardOf(html, id) {
  return new RegExp(
    `<article class="video-match[^"]*" data-video-match="${id}">[\\s\\S]*?<\\/article>`,
  ).exec(html)?.[0] ?? "";
}

test("ids de vídeo y URLs externas se validan", () => {
  assert.equal(validVideoId(VIDEO1), true);
  assert.equal(validVideoId("LinkOnly123"), true);
  assert.equal(validVideoId("corta"), false);
  assert.equal(validVideoId("123456789012"), false);
  assert.equal(validVideoId("abc def ghi"), false);
  assert.equal(validVideoId(null), false);
  assert.equal(videoThumbUrl(VIDEO1), `https://i.ytimg.com/vi/${VIDEO1}/hqdefault.jpg`);
  assert.equal(videoThumbUrl("mal"), "");
  assert.equal(validExternalUrl("https://ok.test/a"), "https://ok.test/a");
  assert.equal(validExternalUrl("http://ok.test"), "http://ok.test");
  assert.equal(validExternalUrl("javascript:alert(1)"), "");
  assert.equal(validExternalUrl("ftp://x.test"), "");
});

test("parseVideoRoute interpreta las rutas de vídeo", () => {
  assert.deepEqual(parseVideoRoute(["video"]), {
    competition: null,
    round: null,
    team: null,
  });
  assert.deepEqual(parseVideoRoute(["video", "laliga"]), {
    competition: "laliga",
    round: null,
    team: null,
  });
  assert.deepEqual(parseVideoRoute(["video", "laliga", "jornada", "17"]), {
    competition: "laliga",
    round: 17,
    team: null,
  });
  assert.deepEqual(parseVideoRoute(["video", "laliga", "jornada", "sin"]), {
    competition: "laliga",
    round: "sin",
    team: null,
  });
  assert.deepEqual(parseVideoRoute(["video", "laliga", "equipo", "equi%20po"]), {
    competition: "laliga",
    round: null,
    team: "equi po",
  });
  assert.deepEqual(parseVideoRoute(["video", "laliga", "jornada", "abc"]), {
    competition: "laliga",
    round: null,
    team: null,
  });
  assert.equal(parseVideoRoute(["editorial"]), null);
});

test("las rutas de jornada y equipo construyen su hash", () => {
  assert.equal(videoCompetitionHash("laliga"), "#/video/laliga");
  assert.equal(videoRoundHash("laliga", 17), "#/video/laliga/jornada/17");
  assert.equal(videoRoundHash("laliga", "sin"), "#/video/laliga/jornada/sin");
  assert.equal(videoTeamHash("laliga", "93"), "#/video/laliga/equipo/93");
  assert.equal(videoTeamHash("a b", "x/y"), "#/video/a%20b/equipo/x%2Fy");
});

test("jornada o equipo desconocidos caen en la jornada actual", () => {
  const data = buildData();
  const unknownRound = resolveVideoView(data, { round: 999, team: null });
  assert.equal(unknownRound.selectedRound, 17);
  const unknownTeam = resolveVideoView(data, { team: "nope" });
  assert.equal(unknownTeam.selectedTeam, null);
  assert.equal(unknownTeam.selectedRound, 17);
  const html = videoHtml(
    data,
    { round: 999, team: "nope" },
    { competitions: [competition()], nowMs: NOW },
  );
  assert.match(html, /<option value="17" selected>Jornada 17<\/option>/);
  assert.match(html, /<h3>Jornada 17<\/h3>/);
});

test("título de la competición, sin pestañas: cada una lleva su bloque", () => {
  const html = videoHtml(buildData(), {}, { nowMs: NOW });
  assert.match(html, /<div class="video-page">/);
  assert.match(html, /<h2>La Liga<\/h2>/);
  assert.equal(html.includes("video-sections"), false);
});

test("selector de jornada sale en current_round con extremos desactivados", () => {
  const data = buildData();
  const html = videoHtml(data, {}, { competitions: [competition()], nowMs: NOW });
  assert.match(html, /<option value="17" selected>Jornada 17<\/option>/);
  assert.match(html, /<option value="16">Jornada 16<\/option>/);
  // Salen también las que no se han jugado (18 a 23), con la 17 elegida.
  assert.match(html, />Jornada 18</);
  assert.match(html, />Jornada 23</);
  assert.match(html, /<option value="sin">Sin jornada<\/option>/);
  assert.ok(html.indexOf('value="sin"') > html.indexOf('value="17"'));
  assert.match(html, /data-video-round-target="16" aria-label="Jornada anterior"><svg/);
  assert.match(html, /data-video-round-target="18" aria-label="Jornada siguiente"><svg/);

  const first = videoHtml(data, { round: 16 }, { nowMs: NOW });
  assert.match(first, /aria-label="Jornada anterior" disabled><svg/);
  const sin = videoHtml(data, { round: "sin" }, { nowMs: NOW });
  assert.match(sin, /aria-label="Jornada siguiente" disabled><svg/);
  const noNull = { ...data, matches: data.matches.filter((match) => match.round != null) };
  const last = videoHtml(noNull, { round: 23 }, { nowMs: NOW });
  assert.match(last, /<h3>Jornada 23<\/h3>/);
  assert.match(last, /aria-label="Jornada siguiente" disabled><svg/);
});

test("filtro de equipo, acceso directo guardado y próxima lista", () => {
  const data = buildData();
  assert.equal(videoTeamKey("laliga"), "lr_video_team_laliga");
  const memory = new Map();
  const storage = {
    getItem: (key) => (memory.has(key) ? memory.get(key) : null),
    setItem: (key, value) => memory.set(key, String(value)),
    removeItem: (key) => memory.delete(key),
  };
  assert.equal(saveVideoTeam("laliga", "1", storage), true);
  assert.equal(memory.get("lr_video_team_laliga"), "1");
  assert.equal(loadVideoTeam("laliga", storage), "1");
  const throwing = {
    getItem() {
      throw new Error("no");
    },
    setItem() {
      throw new Error("no");
    },
    removeItem() {
      throw new Error("no");
    },
  };
  assert.equal(loadVideoTeam("laliga", throwing), null);
  assert.equal(saveVideoTeam("laliga", "1", throwing), false);
  assert.equal(loadVideoTeam("laliga", null), null);
  assert.equal(saveVideoTeam("laliga", "1", null), false);

  const all = videoHtml(
    data,
    {},
    { competitions: [competition()], storedTeam: "1", nowMs: NOW },
  );
  assert.match(
    all,
    /<option value="">Todos los equipos<\/option><option value="1">Athletic<\/option>/,
  );
  const teamSelect = /<select class="video-team-select"[\s\S]*?<\/select>/.exec(all)?.[0] ?? "";
  assert.equal((teamSelect.match(/<option /g) ?? []).length, 21);
  assert.match(
    all,
    /<a class="video-team-shortcut" href="#\/video\/laliga\/equipo\/1">Ver Athletic<\/a>/,
  );
  assert.match(all, /<h3>Jornada 17<\/h3>/);
  assert.equal(all.includes("data-video-round-play"), true);

  const invalidStored = videoHtml(
    data,
    {},
    { competitions: [competition()], storedTeam: "nope", nowMs: NOW },
  );
  assert.equal(invalidStored.includes("video-team-shortcut"), false);

  const filtered = videoHtml(
    data,
    { team: "1" },
    { competitions: [competition()], storedTeam: "1", nowMs: NOW },
  );
  assert.match(filtered, /<option value="1" selected>Athletic<\/option>/);
  assert.equal(filtered.includes("video-team-shortcut"), false);
  assert.match(filtered, /<h3>Athletic<\/h3>/);
  assert.equal(filtered.includes("data-video-round-play"), false);
  assert.ok(filtered.indexOf('data-video-match="m1"') > -1);
  assert.ok(filtered.indexOf('data-video-match="m1"') < filtered.indexOf('data-video-match="m4"'));
  assert.match(filtered, /<h3>Próximos partidos<\/h3>/);
  for (const id of ["u1", "u2", "u3", "u4", "u5"]) {
    assert.match(filtered, new RegExp(`data-video-next="${id}"`));
  }
  assert.equal(filtered.includes('data-video-next="u6"'), false);
  assert.ok(
    filtered.indexOf('data-video-next="u1"') < filtered.indexOf('data-video-next="u5"'),
  );
});

test("goles agrupados por jugador, con minuto y marcas", () => {
  const lines = goalLines(
    [
      { minute: "12'", player: "Lewandowski", side: "home", penalty: true, own: false },
      { minute: "55'", player: "Lewandowski", side: "home", penalty: false, own: false },
      { minute: "73'", player: "N. Tenaglia", side: "home", penalty: false, own: false },
      { minute: "80'", player: "R. Own", side: "home", penalty: false, own: true },
    ],
    "home",
  );
  assert.deepEqual(lines, [
    "Lewandowski 12' (p.), 55'",
    "N. Tenaglia 73'",
    "R. Own 80' (p.p.)",
  ]);
  const html = videoHtml(buildData(), { round: 17 }, { nowMs: NOW });
  assert.match(
    html,
    /<span class="video-goal">Lewandowski 12&#39; \(p\.\), 55&#39;<\/span>/,
  );
  assert.match(html, /<span class="video-goal">N\. Tenaglia 73&#39;<\/span>/);
  assert.match(html, /<span class="video-goal">R\. Own 88&#39; \(p\.p\.\)<\/span>/);
});

test("partido: fecha de Madrid, escudos, marcador, crónicas y miniatura sin iframe", () => {
  const html = videoHtml(buildData(), { round: 17 }, { nowMs: NOW });
  const card = cardOf(html, "m1");
  assert.ok(card.length > 0);
  assert.match(
    card,
    /<span class="video-team-name">Athletic<\/span><img class="video-crest video-crest-home" src="https:\/\/a\.espncdn\.com\/[^"]+" alt="" loading="lazy" width="28" height="28">/,
  );
  assert.match(card, /<div class="video-scoreline">2 – 1<\/div>/);
  assert.match(
    card,
    /<p class="video-meta">lun, 21 dic · 21:00<\/p>/,
  );
  assert.match(
    card,
    /<img class="video-thumb" src="https:\/\/i\.ytimg\.com\/vi\/UguBsuIBthE\/hqdefault\.jpg"/,
  );
  assert.match(card, /data-video-embed="UguBsuIBthE"/);
  assert.equal(card.includes("<iframe"), false);
  assert.equal(html.includes("<iframe"), false);
  assert.match(card, /<details class="video-news"><summary>Crónicas \(2\)<\/summary>/);
  assert.match(
    card,
    /<span class="video-news-source">Marca<\/span> <a href="https:\/\/www\.marca\.com\/cronica" target="_blank" rel="noopener noreferrer">Crónica del Athletic<\/a>/,
  );
});

test("iframe del resumen solo al pulsar, con referrerpolicy obligatorio", () => {
  const iframe = embedIframeHtml(VIDEO1, "Resumen: Athletic – Betis");
  assert.equal(
    iframe,
    `<iframe src="https://www.youtube-nocookie.com/embed/${VIDEO1}?autoplay=1&rel=0&enablejsapi=1" title="Resumen: Athletic – Betis" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>`,
  );
  assert.equal(embedIframeHtml("mal", "x"), "");
  assert.equal(embedIframeHtml('"><script>', "x"), "");
  const js = readFileSync(new URL("../js/video.js", import.meta.url), "utf8");
  assert.match(js, /closePlayers\(container\)/);
  assert.match(js, /\.focus\?\.\(\)/);
  assert.match(js, /"setOption", \["captions", "track", \{\}\]/);
});

test("solo link_id deja enlace externo Ver en YouTube sin iframe", () => {
  const html = videoHtml(buildData(), { round: 17 }, { nowMs: NOW });
  const card = cardOf(html, "m3");
  assert.match(
    card,
    /<a class="video-link-button" href="https:\/\/www\.youtube\.com\/watch\?v=LinkOnly123" target="_blank" rel="noopener noreferrer"/,
  );
  assert.match(card, /<span class="video-link-label">YouTube ↗<\/span>/);
  assert.match(
    card,
    /<img class="video-thumb" src="https:\/\/i\.ytimg\.com\/vi\/LinkOnly123\/hqdefault\.jpg"/,
  );
  assert.equal(card.includes("<iframe"), false);
});

test("post sin vídeo: Resumen pendiente hasta 7 días y luego Sin resumen", () => {
  const kickoff = "2026-12-14T20:00:00+00:00";
  const kickoffMs = Date.parse(kickoff);
  const match = {
    state: "post",
    status: "STATUS_FULL_TIME",
    kickoff,
    embed_id: null,
    link_id: null,
  };
  assert.equal(
    matchStatusLabel(match, kickoffMs + 7 * 24 * 60 * 60 * 1000 - 1),
    "Resumen pendiente",
  );
  assert.equal(
    matchStatusLabel(match, kickoffMs + 7 * 24 * 60 * 60 * 1000),
    "Resumen pendiente",
  );
  assert.equal(
    matchStatusLabel(match, kickoffMs + 7 * 24 * 60 * 60 * 1000 + 1),
    "Sin resumen",
  );
  assert.equal(
    matchStatusLabel({ ...match, link_id: "LinkOnly123" }, kickoffMs + 8 * 24 * 60 * 60 * 1000),
    "",
  );
  const data = buildData();
  const pending = videoHtml(data, { round: 16 }, {
    nowMs: Date.parse("2026-12-15T12:00:00+00:00"),
  });
  assert.match(pending, /Resumen pendiente/);
  const closed = videoHtml(data, { round: 16 }, { nowMs: NOW });
  assert.match(closed, /Sin resumen/);
  const m4 = cardOf(closed, "m4");
  assert.match(m4, /<small class="video-state">Sin resumen<\/small>/);
  assert.equal(/video-embed-button|video-link-button/.test(m4), false);
});

test("estados pre, in y STATUS_POSTPONED", () => {
  const data = buildData();
  const html = videoHtml(data, { round: 16 }, { nowMs: NOW });
  // Los que no se han jugado llevan ficha propia, sin marcador ni vídeo.
  const m5 = cardOf(html, "m5");
  assert.match(m5, /<b>30 dic<\/b><small>Sin hora<\/small>/);
  assert.equal(/video-scoreline|data-video-embed|youtube/.test(m5), false);

  // Antes de la primera jornada se enseña la que dé el servidor.
  const preData = {
    ...data,
    current_round: 16,
    matches: [{ ...data.matches.find((match) => match.id === "m5"), time_valid: true }],
  };
  const preHtml = videoHtml(preData, { round: 16 }, { nowMs: NOW });
  assert.match(preHtml, /<b>21:00<\/b><\/span>/);

  const inData = {
    ...data,
    matches: [
      {
        ...data.matches.find((match) => match.id === "m1"),
        state: "in",
        status: "STATUS_IN_PROGRESS",
        embed_id: null,
        link_id: null,
      },
    ],
  };
  const inHtml = videoHtml(inData, { round: 17 }, { nowMs: NOW });
  assert.match(inHtml, /<div class="video-scoreline">2 – 1<\/div>/);
  assert.match(inHtml, /<small class="video-state is-live">En juego<\/small>/);

  const postponedData = {
    ...data,
    current_round: 16,
    matches: [
      {
        ...data.matches.find((match) => match.id === "m5"),
        status: "STATUS_POSTPONED",
      },
    ],
  };
  const postponedHtml = videoHtml(postponedData, { round: 16 }, { nowMs: NOW });
  assert.match(postponedHtml, /<small>Aplazado<\/small>/);
});

test("Ver la jornada seguida: solo con 2+ resúmenes, en orden de kickoff y sin filtro de equipo", () => {
  const data = buildData();
  const html = videoHtml(data, { round: 17 }, { nowMs: NOW });
  assert.match(html, /Ver la jornada seguida \(2 resúmenes\)/);
  assert.match(html, /data-video-embeds="UguBsuIBthE,abcdefghijk"/);
  assert.equal(
    roundPlayerUrl([VIDEO1, VIDEO2]),
    `https://www.youtube-nocookie.com/embed/${VIDEO1}?playlist=${VIDEO2}&autoplay=1&rel=0&enablejsapi=1`,
  );
  assert.equal(
    roundPlayerUrl([VIDEO1, VIDEO2, "mal"]),
    `https://www.youtube-nocookie.com/embed/${VIDEO1}?playlist=${VIDEO2}&autoplay=1&rel=0&enablejsapi=1`,
  );
  assert.equal(roundPlayerUrl(["mal"]), "");
  const iframe = roundPlayerIframeHtml([VIDEO1, VIDEO2], "Resumen de la jornada");
  assert.match(iframe, /referrerpolicy="strict-origin-when-cross-origin"/);
  assert.match(
    iframe,
    /src="https:\/\/www\.youtube-nocookie\.com\/embed\/UguBsuIBthE\?playlist=abcdefghijk&autoplay=1&rel=0&enablejsapi=1"/,
  );
  const filtered = videoHtml(data, { team: "1" }, { nowMs: NOW });
  assert.equal(filtered.includes("Ver la jornada seguida"), false);
  const oneEmbed = videoHtml(
    {
      ...data,
      matches: data.matches.map((match) =>
        match.id === "m2" ? { ...match, embed_id: null } : match,
      ),
    },
    { round: 17 },
    { nowMs: NOW },
  );
  assert.equal(oneEmbed.includes("Ver la jornada seguida"), false);
});

test("clasificación: tabla, enlaces de equipo, notas y leyenda solo presentes", () => {
  const data = buildData();
  const html = videoHtml(data, {}, { nowMs: NOW });
  assert.match(
    html,
    /<details class="video-standings">\s*<summary>Clasificación<\/summary>/,
  );
  assert.match(html, /<div class="video-table"><table>/);
  assert.match(html, /<caption class="visually-hidden">Clasificación<\/caption>/);
  assert.match(html, /<abbr title="Partidos jugados">PJ<\/abbr>/);
  assert.match(html, /<abbr title="Diferencia de goles">DG<\/abbr>/);
  assert.match(html, /<abbr title="Puntos">Pts<\/abbr>/);
  assert.match(html, /<a href="#\/video\/laliga\/equipo\/1">Athletic<\/a>/);
  assert.match(html, /class="video-standing-row video-note-champions"/);
  assert.match(html, /class="video-standing-row video-note-europa"/);
  assert.match(html, /class="video-standing-row video-note-relegation"/);
  assert.match(
    html,
    /<ul class="video-legend"><li class="video-legend-champions">Champions<\/li><li class="video-legend-europa">Europa<\/li><li class="video-legend-conference">Conference<\/li><li class="video-legend-relegation">Descenso<\/li><\/ul>/,
  );
  const filtered = videoHtml(data, { team: "1" }, { nowMs: NOW });
  assert.match(filtered, /class="video-standing-row[^"]*is-active"/);

  const only = {
    ...data,
    standings: data.standings.map((row, index) => ({
      ...row,
      note: index === 0 ? "Champions League" : null,
    })),
  };
  const onlyHtml = videoHtml(only, {}, { nowMs: NOW });
  assert.match(onlyHtml, /video-legend-champions/);
  assert.equal(onlyHtml.includes("video-legend-europa"), false);
  assert.equal(onlyHtml.includes("video-legend-relegation"), false);
});

test("partidos sin jornada: opción Sin jornada solo si existen y ruta propia", () => {
  const data = buildData();
  const html = videoHtml(data, { round: "sin" }, { nowMs: NOW });
  assert.match(html, /<option value="sin" selected>Sin jornada<\/option>/);
  assert.match(html, /<h3>Sin jornada<\/h3>/);
  assert.match(html, /data-video-match="m6"/);
  const noNull = { ...data, matches: data.matches.filter((match) => match.round != null) };
  const noNullHtml = videoHtml(noNull, {}, { nowMs: NOW });
  assert.equal(noNullHtml.includes('value="sin"'), false);
});

test("escapa todo texto y descarta ids y URLs no válidos", () => {
  const data = buildData();
  const evil = `"><script>alert(1)</script>&`;
  const updated = {
    ...data,
    teams: data.teams.map((team) =>
      team.id === "1" ? { ...team, name: evil, logo: "javascript:alert(1)" } : team,
    ),
    matches: data.matches.map((match) =>
      match.id === "m1"
        ? {
            ...match,
            embed_id: evil,
            link_id: "mal",
            news: [
              { source_name: evil, title: evil, url: "javascript:alert(1)" },
              { source_name: "AS", title: "Bien <b>x</b>", url: "https://as.com/a?x=1&y=2" },
            ],
          }
        : match,
    ),
  };
  const html = videoHtml(updated, { round: 17 }, { nowMs: NOW });
  assert.equal(html.includes("<script>alert(1)</script>"), false);
  assert.equal(html.includes('href="javascript:'), false);
  assert.equal(html.includes('src="javascript:'), false);
  assert.ok(html.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
  const card = cardOf(html, "m1");
  assert.equal(card.includes("data-video-embed"), false);
  assert.equal(card.includes("video-link-button"), false);
  assert.equal(card.includes("javascript:"), false);
  assert.match(card, /Crónicas \(1\)/);
  assert.match(card, /href="https:\/\/as\.com\/a\?x=1&amp;y=2"/);
});

test("estados vacíos, esqueleto y página sin competiciones", () => {
  const empty = { ...buildData(), matches: [] };
  assert.match(
    videoHtml(empty, {}, { nowMs: NOW }),
    /<div class="empty"><p>Todavía no hay partidos\.<\/p><\/div>/,
  );
  assert.match(videoSkeletonHtml(), /class="sk /);
});

test("La Liga vive en Deportes: los enlaces antiguos llevan allí y navegar no recarga la página", () => {
  const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
  assert.match(app, /const LIGA_VIEW = "deportes";/);
  assert.match(app, /state\.ligaLink = segments;\s*location\.replace\(`#\/v\/\$\{LIGA_VIEW\}`\)/);
  assert.match(app, /if \(key === LIGA_VIEW\) startLiga\(\);/);
  assert.match(app, /if \(opening\) opening\.after\(liga\.node\);/);
  const navigation = /function navigateLigaBlock[\s\S]*?\n\}/.exec(app)?.[0] ?? "";
  assert.ok(navigation);
  assert.equal(/location\.|api\./.test(navigation), false);
});

test("los enlaces de equipo navegan dentro del bloque, salvo si se abren en otra pestaña", () => {
  const listeners = {};
  const visited = [];
  const container = {
    addEventListener: (type, handler) => { listeners[type] = handler; },
    querySelector: () => null,
  };
  wireVideo(container, buildData(), { navigate: (hash) => visited.push(hash) });
  const href = videoTeamHash("laliga", "93");
  const link = { getAttribute: () => href };
  const target = { closest: (selector) => (selector.startsWith("a[") ? link : null) };
  let prevented = 0;
  const event = { target, preventDefault: () => { prevented += 1; } };
  listeners.click(event);
  listeners.click({ ...event, ctrlKey: true });
  assert.deepEqual(visited, [href]);
  assert.equal(prevented, 1);
});

test("index.html enlaza video.css tras editorial.css y el CSS no desborda", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const editorial = html.indexOf('href="css/editorial.css"');
  const video = html.indexOf('href="css/video.css"');
  assert.ok(editorial > -1);
  assert.ok(video > editorial);
  const css = readFileSync(new URL("../css/video.css", import.meta.url), "utf8");
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(css), false);
  assert.equal(/box-shadow/.test(css), false);
  assert.match(css, /repeat\(auto-fill, minmax\(156px, 1fr\)\)/);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
  assert.match(css, /@media \(min-width: 1000px\)/);
  assert.match(css, /grid-template-columns: minmax\(0, 1fr\) 20rem/);
});

test("cada gol lleva su marca de penalti o propia puerta, no todos los del jugador", () => {
  const goals = [
    { minute: "12'", player: "A", side: "home", penalty: true, own: false },
    { minute: "55'", player: "A", side: "home", penalty: false, own: false },
    { minute: "60'", player: "B", side: "home", penalty: false, own: true },
  ];
  assert.deepEqual(goalLines(goals, "home"), ["A 12' (p.), 55'", "B 60' (p.p.)"]);
});

test("un aplazado no enseña marcador y va con los próximos del equipo", () => {
  const html = videoHtml(
    {
      id: "laliga",
      teams: [{ id: "1", name: "Uno" }, { id: "2", name: "Dos" }],
      standings: [],
      matches: [{
        id: "9", round: 3, kickoff: "2026-12-01T20:00:00+00:00", time_valid: true,
        state: "post", status: "STATUS_POSTPONED", home_id: "1", away_id: "2",
        home_score: 0, away_score: 0, goals: [], news: [],
      }],
    },
    { team: "1" },
  );
  assert.match(html, /data-video-next="9"/);
  assert.equal(html.includes('data-video-match="9"'), false);
});

test("con filtro de equipo, ninguna jornada sale elegida y se puede volver a la actual", () => {
  const html = videoHtml(buildData(), { team: buildData().teams[0].id }, { nowMs: NOW });
  assert.match(html, /<option value="" selected>Todas las jornadas<\/option>/);
  assert.equal(/<option value="\d+" selected>Jornada \d+</.test(html), false);
});

test("no hay barra de tamaño", () => {
  assert.equal(/type="range"|video-zoom/.test(videoHtml(buildData(), {}, { nowMs: NOW })), false);
});

test("las zonas europeas van seguidas: una marca suelta más abajo no cuenta", () => {
  const data = buildData();
  const notes = { 1: "Champions League", 2: "Europa League", 3: "Conference League qualifying", 10: "Europa League", 20: "Relegation" };
  const standings = data.standings.map((row) => ({ ...row, note: notes[row.rank] ?? null }));
  const html = videoHtml({ ...data, standings }, {}, { nowMs: NOW });
  assert.equal(html.match(/video-note-europa/g).length, 1);
  assert.equal(html.match(/video-note-conference/g).length, 1);
  assert.equal(html.match(/video-note-relegation/g).length, 1);
});

function championsData() {
  const teams = [
    { id: "86", name: "Real Madrid", logo: logo("86"), featured: true },
    { id: "359", name: "Arsenal", logo: logo("359"), featured: false },
    { id: "887", name: "AEK Atenas", logo: logo("887"), featured: false },
    { id: "4411", name: "LASK", logo: logo("4411"), featured: false },
  ];
  const match = (id, round, hour, home_id, away_id) => ({
    id,
    round,
    kickoff: `2026-12-09T${hour}:00:00+00:00`,
    time_valid: true,
    state: "post",
    status: "STATUS_FULL_TIME",
    home_id,
    away_id,
    home_score: 2,
    away_score: 4,
    goals: [],
    embed_id: null,
    link_id: null,
    news: [],
  });
  const row = (rank, team, note) => ({ rank, team_id: team.id, team: team.name, played: 6, diff: 0, points: 0, note });
  return {
    id: "champions",
    name: "Champions League",
    current_round: 6,
    round_names: { 9: "Repesca", 10: "Octavos" },
    teams,
    standings: [
      row(1, teams[0], "Qualifies for round of 16"),
      row(9, teams[1], "Knockout phase playoffs - seeded"),
      row(17, teams[2], "Knockout phase playoffs - unseeded"),
      row(25, teams[3], "Eliminated"),
    ],
    matches: [match("temprano", 6, "17", "887", "4411"), match("madrid", 6, "20", "359", "86"), match("cruce", 9, "20", "887", "359")],
  };
}

test("Champions: primero los partidos de equipos destacados", () => {
  const html = videoHtml(championsData(), {}, { nowMs: NOW });
  assert.ok(html.indexOf('data-video-match="madrid"') < html.indexOf('data-video-match="temprano"'));
});

test("Champions: las eliminatorias salen con su nombre en el selector, el título y la lista", () => {
  const html = videoHtml(championsData(), { round: 9 }, { nowMs: NOW });
  assert.match(html, /<option value="6">Jornada 6<\/option>/);
  assert.match(html, /<option value="9" selected>Repesca<\/option>/);
  assert.match(html, /<h3>Repesca<\/h3>/);
  const data = championsData();
  data.matches[2].state = "pre";
  assert.match(videoHtml(data, { team: "359" }, { nowMs: NOW }), /video-next-round">Repesca</);
});

test("Champions: zonas de octavos, repesca y eliminado, con su leyenda", () => {
  const html = videoHtml(championsData(), {}, { nowMs: NOW });
  assert.equal(html.match(/video-note-last16/g)?.length, 1);
  assert.equal(html.match(/video-note-playoff/g)?.length, 2);
  assert.equal(html.match(/video-note-eliminated/g)?.length, 1);
  const legend = Array.from(html.matchAll(/<li class="video-legend-[^"]+">([^<]+)</g), (found) => found[1]);
  assert.deepEqual(legend, ["Octavos", "Repesca", "Eliminado"]);
});
