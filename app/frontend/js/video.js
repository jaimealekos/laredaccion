/* Bloque de una competición (La Liga, Champions) en Deportes: jornadas, equipos, partidos y clasificación. */

import { escapeHtml as esc } from "./format.js";

const VALID_VIDEO_ID = /^[\w-]{11}$/;
const TEAM_STORAGE_PREFIX = "lr_video_team_";
const icon = (body) =>
  `<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">${body}</svg>`;
const stroke = (d) =>
  icon(`<path d="${d}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"></path>`);
const PREV_ICON = stroke("M10 3L5 8l5 5");
const NEXT_ICON = stroke("M6 3l5 5-5 5");
const PLAY_ICON = icon('<path d="M4 2.5v11l9-5.5z" fill="currentColor"></path>');
const PLAY_BADGE =
  '<span class="video-play" aria-hidden="true"><svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false"><path d="M8 5v14l11-7z" fill="currentColor"></path></svg></span>';
const PLAYER_ORIGIN = "https://www.youtube-nocookie.com";
const PLAYER_UNSTARTED = -1;
const PLAYER_PLAYING = 1;
/* Los subtítulos se cargan poco después de empezar el vídeo. */
const CAPTIONS_OFF_MS = 3000;
/* Zonas de la clasificación, en el orden de la leyenda. */
const ZONE_LABELS = {
  champions: "Champions",
  europa: "Europa",
  conference: "Conference",
  relegation: "Descenso",
  last16: "Octavos",
  playoff: "Repesca",
  eliminated: "Eliminado",
};
const PENDING_DAYS = 7;
const DAY_MS = 24 * 60 * 60 * 1000;
const WIRE_CONTROLLERS = new WeakMap();

const DATE_FORMAT = new Intl.DateTimeFormat("es-ES", {
  weekday: "short",
  day: "numeric",
  month: "short",
  timeZone: "Europe/Madrid",
});
const SHORT_DATE_FORMAT = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  month: "short",
  timeZone: "Europe/Madrid",
});
const TIME_FORMAT = new Intl.DateTimeFormat("es-ES", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "Europe/Madrid",
});

function list(value) {
  return Array.isArray(value) ? value : [];
}

function clean(value) {
  return String(value ?? "").trim();
}

function cleanPart(value) {
  return String(value ?? "").replace(/\.$/, "");
}

function decodeSegment(value) {
  try {
    return decodeURIComponent(String(value ?? ""));
  } catch {
    return String(value ?? "");
  }
}

function dateParts(kickoff) {
  const value = clean(kickoff);
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  const datePartsMap = Object.fromEntries(
    DATE_FORMAT.formatToParts(date).map((part) => [part.type, part.value]),
  );
  const shortPartsMap = Object.fromEntries(
    SHORT_DATE_FORMAT.formatToParts(date).map((part) => [part.type, part.value]),
  );
  const timePartsMap = Object.fromEntries(
    TIME_FORMAT.formatToParts(date).map((part) => [part.type, part.value]),
  );
  return {
    date: `${cleanPart(datePartsMap.weekday)}, ${cleanPart(datePartsMap.day)} ${cleanPart(datePartsMap.month)}`,
    shortDate: `${cleanPart(shortPartsMap.day)} ${cleanPart(shortPartsMap.month)}`,
    time: `${cleanPart(timePartsMap.hour)}:${cleanPart(timePartsMap.minute)}`,
  };
}

function timeText(kickoff) {
  return dateParts(kickoff)?.time ?? "";
}

function shortDateText(kickoff) {
  return dateParts(kickoff)?.shortDate ?? "";
}

function matchDateText(match) {
  const parts = dateParts(match?.kickoff);
  if (!parts) return "";
  return `${parts.date} · ${parts.time}`;
}

function defaultStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

export function validVideoId(value) {
  return typeof value === "string" && VALID_VIDEO_ID.test(value);
}

export function validExternalUrl(value) {
  const text = clean(value);
  return /^https?:\/\//i.test(text) ? text : "";
}

export function videoThumbUrl(id) {
  return validVideoId(id) ? `https://i.ytimg.com/vi/${id}/hqdefault.jpg` : "";
}

export function videoTeamKey(competitionId) {
  return `${TEAM_STORAGE_PREFIX}${String(competitionId ?? "")}`;
}

export function loadVideoTeam(competitionId, storage = defaultStorage()) {
  if (!storage) return null;
  try {
    const value = storage.getItem(videoTeamKey(competitionId));
    const text = clean(value);
    return text || null;
  } catch {
    return null;
  }
}

export function saveVideoTeam(competitionId, teamId, storage = defaultStorage()) {
  if (!storage) return false;
  try {
    const value = clean(teamId);
    if (value) storage.setItem(videoTeamKey(competitionId), value);
    else storage.removeItem?.(videoTeamKey(competitionId));
    return true;
  } catch {
    return false;
  }
}

export function videoCompetitionHash(competitionId) {
  return `#/video/${encodeURIComponent(String(competitionId ?? ""))}`;
}

export function videoRoundHash(competitionId, round) {
  return `#/video/${encodeURIComponent(String(competitionId ?? ""))}/jornada/${encodeURIComponent(String(round ?? ""))}`;
}

export function videoTeamHash(competitionId, teamId) {
  return `#/video/${encodeURIComponent(String(competitionId ?? ""))}/equipo/${encodeURIComponent(String(teamId ?? ""))}`;
}

export function parseVideoRoute(segments = []) {
  const parts = list(segments);
  if (parts[0] !== "video") return null;
  const competition = parts[1] === undefined || parts[1] === "" ? null : decodeSegment(parts[1]);
  let round = null;
  let team = null;
  if (parts[2] === "jornada") {
    const raw = parts[3] === undefined ? "" : decodeSegment(parts[3]);
    if (raw === "sin") round = "sin";
    else if (/^\d+$/.test(raw)) round = Number(raw);
  } else if (parts[2] === "equipo" && parts[3] !== undefined) {
    team = clean(decodeSegment(parts[3])) || null;
  }
  return { competition, round, team };
}

export function resolveVideoView(data = {}, route = {}) {
  // Todas las jornadas; de entrada, la que dé el servidor: la última jugada.
  const matches = list(data?.matches);
  const teams = list(data?.teams);
  const rounds = Array.from(
    new Set(
      matches
        .map((match) => match?.round)
        .filter((round) => Number.isInteger(round)),
    ),
  ).sort((a, b) => a - b);
  const hasNoRound = matches.some((match) => match?.round == null);
  const currentRound =
    Number.isInteger(data?.current_round) && rounds.includes(data.current_round)
      ? data.current_round
      : rounds.length
        ? rounds[0]
        : hasNoRound
          ? "sin"
          : null;

  const routeRound = route?.round;
  let selectedRound;
  if (routeRound === "sin" || routeRound === "none") {
    selectedRound = hasNoRound ? "sin" : currentRound;
  } else if (Number.isInteger(routeRound) && rounds.includes(routeRound)) {
    selectedRound = routeRound;
  } else {
    selectedRound = currentRound;
  }

  const routeTeam = route?.team == null ? "" : clean(route.team);
  const selectedTeam =
    routeTeam && teams.some((team) => String(team?.id) === routeTeam) ? routeTeam : null;
  const activeTeam = selectedTeam
    ? (teams.find((team) => String(team?.id) === selectedTeam) ?? null)
    : null;

  return {
    rounds,
    hasNoRound,
    selectedRound,
    selectedTeam,
    activeTeam,
    currentRound,
    filtered: Boolean(selectedTeam),
  };
}

/** Aplazado: ESPN lo da como terminado, pero no se ha jugado ni tiene marcador. */
function isPostponed(match) {
  return match?.status === "STATUS_POSTPONED";
}

function isPlayed(match) {
  return match?.state === "post" && !isPostponed(match);
}

function isStarted(match) {
  return match?.state === "in" || isPlayed(match);
}

export function matchStatusLabel(match, nowMs = Date.now()) {
  if (isPostponed(match)) return "Aplazado";
  if (match?.state === "in") return "En juego";
  if (match?.state === "post") {
    if (validVideoId(match?.embed_id) || validVideoId(match?.link_id)) return "";
    const kickoff = Date.parse(clean(match?.kickoff));
    if (!Number.isFinite(kickoff)) return "Sin resumen";
    const limit = kickoff + PENDING_DAYS * DAY_MS;
    return nowMs <= limit ? "Resumen pendiente" : "Sin resumen";
  }
  return "";
}

/** «Jornada 6», o el nombre de la fase en las eliminatorias. */
function roundLabel(data, round) {
  return clean(data?.round_names?.[round]) || `Jornada ${round}`;
}

function matchScoreText(match) {
  if (Number.isFinite(match?.home_score) && Number.isFinite(match?.away_score)) {
    return `${match.home_score} – ${match.away_score}`;
  }
  return "–";
}

export function goalLines(goals = [], side = "home") {
  const groups = new Map();
  for (const goal of list(goals)) {
    if (!goal || goal.side !== side) continue;
    const player = clean(goal.player);
    const minute = clean(goal.minute);
    let group = groups.get(player);
    if (!group) {
      group = { player, minutes: [] };
      groups.set(player, group);
    }
    const flag = goal.own ? "(p.p.)" : goal.penalty ? "(p.)" : "";
    const text = [minute, flag].filter(Boolean).join(" ");
    if (text) group.minutes.push(text);
  }
  return Array.from(groups.values()).map((group) => {
    const minutes = group.minutes.length ? ` ${group.minutes.join(", ")}` : "";
    return `${group.player}${minutes}`.trim();
  });
}

/** Dirección del reproductor; `enablejsapi` hace falta para apagarle los subtítulos. */
function playerUrl(id, playlist = []) {
  const list = playlist.length ? `playlist=${playlist.join(",")}&` : "";
  return `${PLAYER_ORIGIN}/embed/${id}?${list}autoplay=1&rel=0&enablejsapi=1`;
}

/**
 * Apaga los subtítulos al empezar cada vídeo. YouTube no tiene parámetro para ello
 * (`cc_load_policy=0` no los quita). Pasado el arranque no se tocan: quien los active los conserva.
 */
function captionsOff(frame) {
  const post = (message) =>
    frame.contentWindow?.postMessage(
      JSON.stringify({ ...message, id: 1, channel: "widget" }),
      PLAYER_ORIGIN,
    );
  const command = (func, args) => post({ event: "command", func, args });
  let until = Number.POSITIVE_INFINITY;
  const onMessage = (event) => {
    if (!frame.isConnected) {
      window.removeEventListener("message", onMessage);
      return;
    }
    if (event.source !== frame.contentWindow || event.origin !== PLAYER_ORIGIN) return;
    let message;
    try {
      message = JSON.parse(event.data);
    } catch {
      return; // No es un mensaje del reproductor.
    }
    if (message.event === "onReady") command("addEventListener", ["onApiChange"]);
    const state = message.info?.playerState;
    if (state === PLAYER_UNSTARTED) until = Number.POSITIVE_INFINITY;
    if (state === PLAYER_PLAYING && until === Number.POSITIVE_INFINITY) {
      until = Date.now() + CAPTIONS_OFF_MS;
    }
    if (Date.now() > until) return;
    if (message.event === "onApiChange" || state === PLAYER_PLAYING) {
      command("setOption", ["captions", "track", {}]);
    }
  };
  window.addEventListener("message", onMessage);
  frame.addEventListener("load", () => post({ event: "listening" }));
}

/** Pone en marcha el reproductor recién insertado en `slot`. */
function startPlayer(slot) {
  const frame = slot.querySelector("iframe");
  if (!frame) return;
  captionsOff(frame);
  frame.focus?.();
}

export function embedIframeHtml(id, title = "") {
  if (!validVideoId(id)) return "";
  return `<iframe src="${playerUrl(id)}" title="${esc(title)}" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>`;
}

export function roundPlayerUrl(ids = []) {
  const valid = list(ids).filter(validVideoId);
  if (!valid.length) return "";
  const [first, ...rest] = valid;
  return playerUrl(first, rest);
}

export function roundPlayerIframeHtml(ids = [], title = "Resumen de la jornada") {
  const src = roundPlayerUrl(ids);
  if (!src) return "";
  return `<iframe src="${src}" title="${esc(title)}" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>`;
}

function compareKickoffAsc(a, b) {
  const ta = Date.parse(clean(a?.kickoff));
  const tb = Date.parse(clean(b?.kickoff));
  const na = Number.isFinite(ta) ? ta : Number.POSITIVE_INFINITY;
  const nb = Number.isFinite(tb) ? tb : Number.POSITIVE_INFINITY;
  if (na !== nb) return na - nb;
  return String(a?.id ?? "").localeCompare(String(b?.id ?? ""));
}

function compareKickoffDesc(a, b) {
  const ta = Date.parse(clean(a?.kickoff));
  const tb = Date.parse(clean(b?.kickoff));
  const na = Number.isFinite(ta) ? ta : Number.NEGATIVE_INFINITY;
  const nb = Number.isFinite(tb) ? tb : Number.NEGATIVE_INFINITY;
  if (na !== nb) return nb - na;
  return String(a?.id ?? "").localeCompare(String(b?.id ?? ""));
}

function teamOf(data, match, side) {
  const id = String((side === "home" ? match?.home_id : match?.away_id) ?? "");
  const team = list(data?.teams).find((item) => String(item?.id) === id);
  const fallbackName = side === "home" ? match?.home_name : match?.away_name;
  const fallbackLogo = side === "home" ? match?.home_logo : match?.away_logo;
  return {
    id,
    name: String(team?.name ?? fallbackName ?? id),
    logo: team?.logo ?? fallbackLogo ?? null,
  };
}

function crestHtml(logo, className) {
  const url = validExternalUrl(logo);
  if (!url) return "";
  return `<img class="${className}" src="${esc(url)}" alt="" loading="lazy" width="28" height="28">`;
}

function notesTone(note) {
  const text = clean(note);
  if (/^Champions/i.test(text)) return "champions";
  if (/^Europa/i.test(text)) return "europa";
  if (/^Conference/i.test(text)) return "conference";
  if (/^Relegation/i.test(text)) return "relegation";
  if (/^Qualifies for round of 16/i.test(text)) return "last16";
  if (/^Knockout phase playoffs/i.test(text)) return "playoff";
  if (/^Eliminated/i.test(text)) return "eliminated";
  return "";
}

/**
 * Zona de cada fila. Las europeas van seguidas desde el primer puesto: ESPN deja marcas
 * sueltas más abajo (el 10.º, en diciembre de 2026) que no corresponden a la clasificación.
 */
function standingTones(rows) {
  let european = true;
  return rows.map((row) => {
    const tone = notesTone(row?.note);
    if (tone === "relegation" || tone === "eliminated") return tone;
    european = european && Boolean(tone);
    return european ? tone : "";
  });
}

/** Sin vídeo que enseñar: los dos escudos y, entre ellos, lo que pasa con el partido. */
function crestsMediaHtml(home, away, middle) {
  return `<div class="video-media video-preview">
      ${crestHtml(home.logo, "video-preview-crest") || "<span></span>"}
      <span class="video-preview-when">${middle}</span>
      ${crestHtml(away.logo, "video-preview-crest") || "<span></span>"}
    </div>`;
}

function goalsHtml(goals) {
  const home = goalLines(goals, "home");
  const away = goalLines(goals, "away");
  if (!home.length && !away.length) return "";
  return `<div class="video-goals">
    <div class="video-goals-home">${home.map((line) => `<span class="video-goal">${esc(line)}</span>`).join("")}</div>
    <div class="video-goals-away">${away.map((line) => `<span class="video-goal">${esc(line)}</span>`).join("")}</div>
  </div>`;
}

function newsHtml(news) {
  const items = list(news).filter((item) => validExternalUrl(item?.url));
  if (!items.length) return "";
  return `<details class="video-news"><summary>Crónicas (${items.length})</summary>
    <ul class="video-news-list">${items
      .map(
        (item) =>
          `<li><span class="video-news-source">${esc(item?.source_name ?? "")}</span> <a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item?.title ?? "")}</a></li>`,
      )
      .join("")}</ul>
  </details>`;
}

function matchHtml(match, data, nowMs) {
  const home = teamOf(data, match, "home");
  const away = teamOf(data, match, "away");
  const embedId = validVideoId(match?.embed_id) ? match.embed_id : null;
  const linkId = validVideoId(match?.link_id) ? match.link_id : null;
  const score = matchScoreText(match);
  const iframeTitle = `Resumen: ${home.name} – ${away.name}`;
  const summaryLabel = `Ver el resumen: ${home.name} ${score} ${away.name}`;
  let media = "";
  if (embedId) {
    media = `<div class="video-media" data-video-media>
      <button type="button" class="video-embed-button" data-video-embed="${esc(embedId)}" data-video-iframe-title="${esc(iframeTitle)}" aria-label="${esc(summaryLabel)}">
        <img class="video-thumb" src="${esc(videoThumbUrl(embedId))}" alt="" loading="lazy">
        ${PLAY_BADGE}
      </button>
    </div>`;
  } else if (linkId) {
    const watchUrl = `https://www.youtube.com/watch?v=${linkId}`;
    media = `<div class="video-media" data-video-media>
      <a class="video-link-button" href="${esc(watchUrl)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(`Ver en YouTube: ${home.name} ${score} ${away.name}`)}">
        <img class="video-thumb" src="${esc(videoThumbUrl(linkId))}" alt="" loading="lazy">
        ${PLAY_BADGE}
        <span class="video-link-label">YouTube ↗</span>
      </a>
    </div>`;
  } else {
    const status = matchStatusLabel(match, nowMs);
    const live = status === "En juego" ? " is-live" : "";
    media = crestsMediaHtml(home, away, `<small class="video-state${live}">${esc(status)}</small>`);
  }
  const date = matchDateText(match);
  return `<article class="video-match" data-video-match="${esc(match?.id ?? "")}">
    ${media}
    <div class="video-score">
      <div class="video-team video-team-home"><span class="video-team-name">${esc(home.name)}</span>${crestHtml(home.logo, "video-crest video-crest-home")}</div>
      <div class="video-scoreline">${esc(score)}</div>
      <div class="video-team video-team-away">${crestHtml(away.logo, "video-crest video-crest-away")}<span class="video-team-name">${esc(away.name)}</span></div>
    </div>
    ${goalsHtml(match?.goals)}
    ${date ? `<p class="video-meta">${esc(date)}</p>` : ""}
    ${newsHtml(match?.news)}
  </article>`;
}

/** Partidos de la jornada por hora; primero, los de equipos destacados si los hay. */
function roundMatches(data, round) {
  const featured = new Set(
    list(data?.teams).filter((team) => team?.featured).map((team) => String(team.id)),
  );
  const order = (match) =>
    featured.has(String(match?.home_id)) || featured.has(String(match?.away_id)) ? 0 : 1;
  return list(data?.matches)
    .filter((match) => (round === "sin" ? match?.round == null : match?.round === round))
    .sort((a, b) => order(a) - order(b) || compareKickoffAsc(a, b));
}

/** Botón que pone todos los resúmenes de la jornada; sin él si no hay al menos dos. */
function roundPlayHtml(data, view) {
  if (view.selectedTeam) return "";
  const embeds = roundMatches(data, view.selectedRound)
    .map((match) => match?.embed_id)
    .filter(validVideoId);
  if (embeds.length < 2) return "";
  return `<button type="button" class="video-round-play" data-video-round-play data-video-embeds="${esc(embeds.join(","))}" aria-label="Ver la jornada seguida (${embeds.length} resúmenes)">${PLAY_ICON}<span>Ver la jornada seguida</span></button>`;
}

function roundMainHtml(data, view, nowMs) {
  const matches = list(data?.matches);
  if (!matches.length) return '<div class="empty"><p>Todavía no hay partidos.</p></div>';
  const selected = view.selectedRound;
  const selectedMatches = roundMatches(data, selected);
  if (!selectedMatches.length) {
    return '<div class="empty"><p>Todavía no hay partidos.</p></div>';
  }
  const title = selected === "sin" ? "Sin jornada" : esc(roundLabel(data, selected));
  return `<div class="visually-hidden"><h3>${title}</h3></div>
    <div class="video-round-player" data-video-round-player></div>
    <div class="video-matches">${selectedMatches
      .map((match) => (isStarted(match) ? matchHtml(match, data, nowMs) : previewHtml(match, data)))
      .join("")}</div>`;
}

/** Partido sin jugar: los escudos frente a frente y la hora, en el sitio del vídeo. */
function previewHtml(match, data) {
  const home = teamOf(data, match, "home");
  const away = teamOf(data, match, "away");
  const date = dateParts(match?.kickoff);
  const timed = match?.time_valid !== false && !isPostponed(match);
  const note = isPostponed(match) ? "Aplazado" : timed ? "" : "Sin hora";
  const main = timed ? date?.time : date?.shortDate;
  return `<article class="video-match is-preview" data-video-match="${esc(match?.id ?? "")}">
    ${crestsMediaHtml(home, away, `<b>${esc(main ?? "")}</b>${note ? `<small>${note}</small>` : ""}`)}
    <p class="video-preview-teams"><span>${esc(home.name)}</span> <span>${esc(away.name)}</span></p>
    ${date ? `<p class="video-meta">${esc(date.date)}</p>` : ""}
  </article>`;
}

function teamMainHtml(data, view, nowMs) {
  const team = view.activeTeam;
  const teamId = String(team?.id ?? "");
  const matches = list(data?.matches).filter(
    (match) =>
      String(match?.home_id) === teamId || String(match?.away_id) === teamId,
  );
  const played = matches
    .filter(isPlayed)
    .slice()
    .sort(compareKickoffDesc);
  const upcoming = matches
    .filter((match) => !isPlayed(match))
    .slice()
    .sort(compareKickoffAsc)
    .slice(0, 5);
  if (!played.length && !upcoming.length) {
    return '<div class="empty"><p>Todavía no hay partidos.</p></div>';
  }
  const playedHtml = played.length
    ? `<div class="video-matches">${played.map((match) => matchHtml(match, data, nowMs)).join("")}</div>`
    : "";
  const nextHtml = upcoming.length
    ? `<h3>Próximos partidos</h3>
      <ul class="video-next">${upcoming
        .map((match) => {
          const home = teamOf(data, match, "home");
          const away = teamOf(data, match, "away");
          const date = shortDateText(match?.kickoff);
          const round = match?.round == null ? "Sin jornada" : roundLabel(data, match.round);
          return `<li class="video-next-row" data-video-next="${esc(match?.id ?? "")}">
            <span class="video-next-date">${esc(date)}</span>
            <span class="video-next-match">${esc(home.name)} – ${esc(away.name)}</span>
            <span class="video-next-round">${esc(round)}</span>
          </li>`;
        })
        .join("")}</ul>`
    : "";
  return `<div class="visually-hidden"><h3>${esc(team?.name ?? "")}</h3></div>${playedHtml}${nextHtml}`;
}

function controlsHtml(data, view, storedTeam) {
  const competitionId = String(data?.id ?? "");
  const options = [
    ...view.rounds.map((round) => String(round)),
    ...(view.hasNoRound ? ["sin"] : []),
  ];
  // Con filtro de equipo no hay jornada elegida: así se puede volver a cualquiera.
  const selectedValue =
    view.selectedTeam || view.selectedRound == null ? "" : String(view.selectedRound);
  const index = options.indexOf(selectedValue);
  const prev = index > 0 ? options[index - 1] : null;
  const next = index >= 0 && index < options.length - 1 ? options[index + 1] : null;
  const roundOptions =
    (view.selectedTeam ? '<option value="" selected>Todas las jornadas</option>' : "") +
    view.rounds
      .map(
        (round) =>
          `<option value="${round}"${String(round) === selectedValue ? " selected" : ""}>${esc(roundLabel(data, round))}</option>`,
      )
      .join("") +
    (view.hasNoRound
      ? `<option value="sin"${selectedValue === "sin" ? " selected" : ""}>Sin jornada</option>`
      : "");
  const teamOptions = list(data?.teams)
    .map((team) => {
      const id = String(team?.id ?? "");
      const selected = id === String(view.selectedTeam ?? "");
      return `<option value="${esc(id)}"${selected ? " selected" : ""}>${esc(team?.name ?? "")}</option>`;
    })
    .join("");
  const stored = storedTeam == null ? "" : clean(storedTeam);
  const storedTeamObj =
    !view.selectedTeam && stored
      ? list(data?.teams).find((team) => String(team?.id) === stored)
      : null;
  const shortcut = storedTeamObj
    ? `<a class="video-team-shortcut" href="${esc(videoTeamHash(competitionId, storedTeamObj.id))}">Ver ${esc(storedTeamObj.name ?? "")}</a>`
    : "";
  const prevDisabled = prev == null ? " disabled" : "";
  const nextDisabled = next == null ? " disabled" : "";
  return `<div class="video-controls">
    <h2>${esc(data?.name ?? "")}</h2>
    <div class="video-stepper" role="group" aria-label="Jornada">
      <button type="button" class="video-round-step" data-video-round-target="${prev == null ? "" : esc(prev)}" aria-label="Jornada anterior"${prevDisabled}>${PREV_ICON}</button>
      <select class="video-round-select" aria-label="Jornada" data-video-round>${roundOptions}</select>
      <button type="button" class="video-round-step" data-video-round-target="${next == null ? "" : esc(next)}" aria-label="Jornada siguiente"${nextDisabled}>${NEXT_ICON}</button>
    </div>
    <select class="video-team-select" aria-label="Equipo" data-video-team><option value="">Todos los equipos</option>${teamOptions}</select>
    ${shortcut}
    <div class="video-tools">
      ${roundPlayHtml(data, view)}
    </div>
  </div>`;
}

function standingsHtml(data, view) {
  const rows = list(data?.standings)
    .slice()
    .sort((a, b) => Number(a?.rank ?? 0) - Number(b?.rank ?? 0));
  const competitionId = String(data?.id ?? "");
  const tones = standingTones(rows);
  const body = rows
    .map((row, index) => {
      const teamId = String(row?.team_id ?? "");
      const active = view.selectedTeam && String(view.selectedTeam) === teamId;
      const tone = tones[index];
      const classes = [
        "video-standing-row",
        tone ? `video-note-${tone}` : "",
        active ? "is-active" : "",
      ]
        .filter(Boolean)
        .join(" ");
      const logoUrl = validExternalUrl(row?.logo);
      const crest = logoUrl
        ? `<img class="video-crest video-crest-table" src="${esc(logoUrl)}" alt="" loading="lazy" width="20" height="20">`
        : "";
      return `<tr class="${classes}">
        <td class="video-rank">${esc(row?.rank ?? "")}</td>
        <td><span class="video-team-cell">${crest}<a href="${esc(videoTeamHash(competitionId, teamId))}">${esc(row?.team ?? "")}</a></span></td>
        <td class="video-num">${esc(row?.played ?? "")}</td>
        <td class="video-num">${esc(row?.diff ?? "")}</td>
        <td class="video-num video-points">${esc(row?.points ?? "")}</td>
      </tr>`;
    })
    .join("");
  const present = new Set(tones.filter(Boolean));
  const legendItems = Object.entries(ZONE_LABELS)
    .filter(([tone]) => present.has(tone))
    .map(([tone, label]) => `<li class="video-legend-${tone}">${label}</li>`);
  const legend = legendItems.length
    ? `<ul class="video-legend">${legendItems.join("")}</ul>`
    : "";
  return `<div class="video-table"><table>
    <caption class="visually-hidden">Clasificación</caption>
    <thead><tr>
      <th scope="col" class="video-rank"><abbr title="Puesto">#</abbr></th>
      <th scope="col" class="video-table-title">Clasificación</th>
      <th scope="col" class="video-num"><abbr title="Partidos jugados">PJ</abbr></th>
      <th scope="col" class="video-num"><abbr title="Diferencia de goles">DG</abbr></th>
      <th scope="col" class="video-num"><abbr title="Puntos">Pts</abbr></th>
    </tr></thead>
    <tbody>${body}</tbody>
  </table>${legend}</div>`;
}

export function videoHtml(
  data = {},
  route = {},
  { storedTeam = null, nowMs = Date.now() } = {},
) {
  const view = resolveVideoView(data, route);
  const mainHtml = view.selectedTeam
    ? teamMainHtml(data, view, nowMs)
    : roundMainHtml(data, view, nowMs);
  return `<div class="video-page">
    ${controlsHtml(data, view, storedTeam)}
    <div class="video-layout">
      <div class="video-main">${mainHtml}</div>
      <details class="video-standings">
        <summary>Clasificación</summary>
        ${standingsHtml(data, view)}
      </details>
    </div>
  </div>`;
}

export function videoSkeletonHtml() {
  return '<div class="sk sk-line sk-row"></div>'.repeat(6);
}

function closePlayers(root) {
  root.querySelectorAll("[data-video-media].is-playing").forEach((media) => {
    media.querySelectorAll("iframe").forEach((frame) => frame.remove());
    media.classList.remove("is-playing");
    const button = media.querySelector(".video-embed-button");
    if (button) button.hidden = false;
  });
  root.querySelectorAll(".video-match.is-playing").forEach((article) => {
    article.classList.remove("is-playing");
  });
  root.querySelectorAll("[data-video-round-player]").forEach((slot) => {
    slot.innerHTML = "";
  });
}

export function wireVideo(container, data = {}, options = {}) {
  if (!container?.addEventListener) return;
  WIRE_CONTROLLERS.get(container)?.abort?.();
  const controller =
    typeof AbortController !== "undefined" ? new AbortController() : null;
  if (controller) WIRE_CONTROLLERS.set(container, controller);
  const signal = controller?.signal;
  const storage = options.storage;
  const competitionId = String(data?.id ?? "");
  // El bloque cambia de jornada o de equipo sin que la página salga de Deportes.
  const navigate = options.navigate ?? (() => {});

  container.addEventListener(
    "click",
    (event) => {
      const target = event.target;
      const embedButton = target?.closest?.("[data-video-embed]");
      if (embedButton) {
        const id = String(embedButton.dataset?.videoEmbed ?? "");
        if (!validVideoId(id)) return;
        const media = embedButton.closest("[data-video-media]");
        if (!media) return;
        const title = String(embedButton.dataset?.videoIframeTitle ?? "");
        closePlayers(container);
        const html = embedIframeHtml(id, title);
        if (!html) return;
        embedButton.hidden = true;
        media.classList.add("is-playing");
        embedButton.closest(".video-match")?.classList.add("is-playing");
        media.insertAdjacentHTML("beforeend", html);
        startPlayer(media);
        return;
      }
      const roundButton = target?.closest?.("[data-video-round-play]");
      if (roundButton) {
        const ids = String(roundButton.dataset?.videoEmbeds ?? "")
          .split(",")
          .map((value) => value.trim())
          .filter(validVideoId);
        if (ids.length < 2) return;
        const slot = container.querySelector("[data-video-round-player]");
        if (!slot) return;
        closePlayers(container);
        const html = roundPlayerIframeHtml(ids, "Resumen de la jornada");
        if (!html) return;
        slot.innerHTML = `<div class="video-player">${html}</div>`;
        startPlayer(slot);
        return;
      }
      const link = target?.closest?.('a[href^="#/video/"]');
      if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        navigate(link.getAttribute("href"));
        return;
      }
      const stepButton = target?.closest?.("[data-video-round-target]");
      if (stepButton && !stepButton.disabled) {
        const value = String(stepButton.dataset?.videoRoundTarget ?? "");
        if (value) navigate(videoRoundHash(competitionId, value));
      }
    },
    signal ? { signal } : false,
  );

  container.addEventListener(
    "change",
    (event) => {
      const target = event.target;
      if (target?.matches?.("select[data-video-round]")) {
        const value = clean(target.value);
        if (value === "sin" || /^\d+$/.test(value)) {
          navigate(videoRoundHash(competitionId, value));
        }
        return;
      }
      if (target?.matches?.("select[data-video-team]")) {
        const value = clean(target.value);
        if (value) {
          saveVideoTeam(competitionId, value, storage);
          navigate(videoTeamHash(competitionId, value));
        } else {
          navigate(videoCompetitionHash(competitionId));
        }
      }
    },
    signal ? { signal } : false,
  );

  container.addEventListener(
    "error",
    (event) => {
      const image = event.target;
      if (image && image.tagName === "IMG") image.remove();
    },
    signal ? { capture: true, signal } : true,
  );
}
