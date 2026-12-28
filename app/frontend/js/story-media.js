/* Sección «Titulares por medio» de la ficha: cálculos puros y HTML. */

import { bylineText, escapeHtml as esc } from "./format.js";
import { coverageSummary, titleVersions } from "./coverage.js";
import { titleKeywords } from "./keywords.js";

const MADRID = "Europe/Madrid";

/** Filas de la cronología a la vista; el resto, plegadas. */
const TIMELINE_ROWS = 40;

const CLOCK = new Intl.DateTimeFormat("es-ES", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: MADRID,
});

const SHORT_DAY = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  month: "short",
  timeZone: MADRID,
});

const FULL_DATE = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: MADRID,
});

const LONG_DAY = new Intl.DateTimeFormat("es-ES", {
  weekday: "long",
  day: "numeric",
  month: "long",
  timeZone: MADRID,
});

const DAY_KEY = new Intl.DateTimeFormat("en-GB", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  timeZone: MADRID,
});

const PARTS = new Intl.DateTimeFormat("en-GB", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
  timeZone: MADRID,
});

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function validDate(value) {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

function madridParts(date) {
  const parts = PARTS.formatToParts(date);
  const pick = (type) => Number(parts.find((part) => part.type === type)?.value ?? 0);
  return {
    year: pick("year"),
    month: pick("month"),
    day: pick("day"),
    hour: pick("hour"),
    minute: pick("minute"),
    second: pick("second"),
  };
}

function dayKey(value) {
  const date = validDate(value);
  if (!date) return "";
  const parts = DAY_KEY.formatToParts(date);
  const pick = (type) => parts.find((part) => part.type === type)?.value ?? "";
  return `${pick("year")}-${pick("month")}-${pick("day")}`;
}

function formatClock(value) {
  const date = validDate(value);
  return date ? CLOCK.format(date) : "";
}

function formatFullDate(value) {
  const date = validDate(value);
  return date ? FULL_DATE.format(date) : "";
}

function formatShortDay(value) {
  const date = validDate(value);
  return date ? SHORT_DAY.format(date) : "";
}

function formatLongDay(value) {
  const date = validDate(value);
  if (!date) return "";
  const text = LONG_DAY.format(date);
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}

function timeValue(value) {
  const date = validDate(value);
  return date ? date.getTime() : Number.POSITIVE_INFINITY;
}

function wallMs(value) {
  const date = validDate(value);
  if (!date) return Number.NaN;
  const parts = madridParts(date);
  return Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second,
    date.getUTCMilliseconds(),
  );
}

function wallToInstant(wall) {
  let guess = wall;
  for (let pass = 0; pass < 3; pass += 1) {
    const date = new Date(guess);
    const parts = madridParts(date);
    const actualWall = Date.UTC(
      parts.year,
      parts.month - 1,
      parts.day,
      parts.hour,
      parts.minute,
      parts.second,
      date.getUTCMilliseconds(),
    );
    const diff = wall - actualWall;
    if (diff === 0) break;
    guess += diff;
  }
  return guess;
}

function safeUrl(value) {
  const url = String(value ?? "").trim();
  return /^https?:\/\//i.test(url) ? url : "#";
}

function normalizeComparable(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

/* ---------- lógica pura ---------- */

/** Hora de llegada de la pieza (`source_first_seen` es la del medio en la historia). */
export function arrival(article) {
  return article?.first_seen || article?.source_first_seen || null;
}

/** Piezas por hora de llegada; a la misma hora, por medio. */
function byArrival(articles) {
  return asArray(articles)
    .filter(Boolean)
    .sort((left, right) => {
      const a = timeValue(arrival(left));
      const b = timeValue(arrival(right));
      if (a !== b) return a < b ? -1 : 1;
      return String(left.source_name ?? "").localeCompare(
        String(right.source_name ?? ""),
        "es",
      );
    });
}

function hasPosition(position) {
  return position !== null && position !== undefined && Number.isFinite(Number(position));
}

/** Pieza que representa al medio: la mejor situada en portada o, sin puesto, la primera. */
function mainArticle(articles) {
  return articles.reduce((best, article) => {
    if (!hasPosition(article.position)) return best;
    if (!hasPosition(best.position)) return article;
    return Number(article.position) < Number(best.position) ? article : best;
  });
}

export function titleChanges(article) {
  const versions = titleVersions(article);
  const changes = [];
  for (let index = 1; index < versions.length; index += 1) {
    const before = versions[index - 1].title;
    const after = versions[index].title;
    if (before === after) continue;
    changes.push({ at: versions[index].seenAt, before, after });
  }
  return changes;
}

export function mediaGroups(story) {
  const ordered = byArrival(story?.articles);
  const bySource = new Map();
  for (const article of ordered) {
    const key =
      article.source_id !== null && article.source_id !== undefined
        ? String(article.source_id)
        : String(article.source_name ?? "");
    if (!bySource.has(key)) bySource.set(key, { sourceId: key, articles: [] });
    bySource.get(key).articles.push(article);
  }
  const groups = [];
  for (const { sourceId, articles } of bySource.values()) {
    const main = mainArticle(articles);
    const rest = articles.filter((article) => article !== main);
    const changes = articles.reduce(
      (total, article) => total + titleChanges(article).length,
      0,
    );
    groups.push({
      sourceId,
      source: String(main?.source_name ?? ""),
      author: main?.author ?? null,
      main,
      rest,
      position: hasPosition(main.position) ? Number(main.position) : null,
      arrived: arrival(articles[0]),
      changes,
    });
  }
  return groups;
}

function isWordToken(token) {
  return /^[\p{L}\p{N}]+$/u.test(token);
}

function tokenizeDiff(text) {
  return String(text ?? "").match(/\s+|[\p{L}\p{N}]+|[^\s\p{L}\p{N}]/gu) ?? [];
}

function lcsMatches(before, after) {
  const n = before.length;
  const m = after.length;
  const table = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      table[i][j] =
        before[i] === after[j]
          ? table[i + 1][j + 1] + 1
          : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  const matches = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (before[i] === after[j]) {
      matches.push([i, j]);
      i += 1;
      j += 1;
    } else if (table[i + 1][j] >= table[i][j + 1]) {
      i += 1;
    } else {
      j += 1;
    }
  }
  return matches;
}

export function diffWords(beforeText, afterText) {
  const before = String(beforeText ?? "");
  const after = String(afterText ?? "");
  if (before === after) {
    return before ? [{ type: "same", text: before }] : [];
  }

  const left = tokenizeDiff(before);
  const right = tokenizeDiff(after);
  const matches = lcsMatches(left, right);

  const leftWords = left.filter(isWordToken).length;
  const rightWords = right.filter(isWordToken).length;
  const commonWords = matches.filter(([index]) => isWordToken(left[index])).length;
  const longerWords = Math.max(leftWords, rightWords);
  if (longerWords > 0 && commonWords < 0.4 * longerWords) {
    const result = [];
    if (before) result.push({ type: "del", text: before });
    if (after) result.push({ type: "ins", text: after });
    return result;
  }

  const parts = [];
  let ai = 0;
  let bj = 0;
  for (const [mi, mj] of matches) {
    if (ai < mi || bj < mj) {
      parts.push({
        kind: "gap",
        before: left.slice(ai, mi),
        after: right.slice(bj, mj),
      });
    }
    parts.push({ kind: "same", token: left[mi] });
    ai = mi + 1;
    bj = mj + 1;
  }
  if (ai < left.length || bj < right.length) {
    parts.push({
      kind: "gap",
      before: left.slice(ai),
      after: right.slice(bj),
    });
  }

  const merged = [];
  let index = 0;
  while (index < parts.length) {
    const part = parts[index];
    if (part.kind === "same") {
      let text = part.token;
      let next = index + 1;
      while (next < parts.length && parts[next].kind === "same") {
        text += parts[next].token;
        next += 1;
      }
      const previous = merged[merged.length - 1];
      const following = parts[next];
      if (
        previous?.kind === "gap" &&
        following?.kind === "gap" &&
        text.trim() === ""
      ) {
        previous.before.push(text, ...following.before);
        previous.after.push(text, ...following.after);
        index = next + 1;
        continue;
      }
      merged.push({ kind: "same", text });
      index = next;
      continue;
    }
    merged.push({
      kind: "gap",
      before: [...part.before],
      after: [...part.after],
    });
    index += 1;
  }

  const entries = [];
  for (const part of merged) {
    if (part.kind === "same") {
      if (part.text) entries.push({ type: "same", text: part.text });
      continue;
    }
    const deleted = part.before.join("");
    const inserted = part.after.join("");
    if (deleted) entries.push({ type: "del", text: deleted });
    if (inserted) entries.push({ type: "ins", text: inserted });
  }
  return entries;
}

export function timeline(story) {
  const events = [];
  let order = 0;
  for (const article of byArrival(story?.articles)) {
    events.push({
      type: "piece",
      at: arrival(article),
      article,
      _order: order++,
    });
    for (const change of titleChanges(article)) {
      events.push({
        type: "change",
        at: change.at,
        article,
        before: change.before,
        after: change.after,
        _order: order++,
      });
    }
  }
  events.sort((left, right) => {
    const a = timeValue(left.at);
    const b = timeValue(right.at);
    if (a !== b) {
      if (a === Number.POSITIVE_INFINITY) return 1;
      if (b === Number.POSITIVE_INFINITY) return -1;
      return a - b;
    }
    if (left.type !== right.type) return left.type === "piece" ? -1 : 1;
    return left._order - right._order;
  });
  return events.map(({ _order, ...event }) => event);
}

/** Más horas distintas que estas en una columna no caben en el aviso: se listan los medios sin hora. */
const MAX_BATCHES = 6;

export function arrivalBuckets(articles) {
  const list = asArray(articles)
    .map((article) => ({
      article,
      at: arrival(article),
      wall: wallMs(arrival(article)),
    }))
    .filter((item) => Number.isFinite(item.wall));

  if (list.length === 0) return null;

  const minWall = Math.min(...list.map((item) => item.wall));
  const maxWall = Math.max(...list.map((item) => item.wall));

  const barCount = (width) =>
    Math.floor(maxWall / (width * 60_000)) -
    Math.floor(minWall / (width * 60_000)) +
    1;

  let minutes = null;
  for (const candidate of [30, 60, 120, 180, 360, 720, 1440]) {
    if (barCount(candidate) <= 24) {
      minutes = candidate;
      break;
    }
  }
  if (minutes === null) {
    minutes = 1440;
    while (barCount(minutes) > 24) minutes += 1440;
  }

  const widthMs = minutes * 60_000;
  const firstIndex = Math.floor(minWall / widthMs);
  const lastIndex = Math.floor(maxWall / widthMs);
  const bars = [];
  for (let index = firstIndex; index <= lastIndex; index += 1) {
    const fromWall = index * widthMs;
    const toWall = fromWall + widthMs;
    bars.push({
      from: new Date(wallToInstant(fromWall)).toISOString(),
      to: new Date(wallToInstant(toWall)).toISOString(),
      count: 0,
      batches: [],
    });
  }

  const ordered = [...list].sort((left, right) => left.wall - right.wall);
  for (const item of ordered) {
    const index = Math.floor(item.wall / widthMs) - firstIndex;
    const bar = bars[index];
    if (!bar) continue;
    bar.count += 1;
    const name = String(item.article?.source_name ?? "");
    if (!name) continue;
    const clock = formatClock(item.at);
    let batch = bar.batches.at(-1);
    if (batch?.clock !== clock) {
      batch = { clock, sources: [] };
      bar.batches.push(batch);
    }
    if (!batch.sources.some((source) => source.name === name)) {
      batch.sources.push({ id: item.article?.source_id, name });
    }
  }

  if (bars.filter((bar) => bar.count > 0).length < 2) return null;

  return { minutes, bars };
}

export function facts(story) {
  const articles = asArray(story?.articles);
  const groups = mediaGroups(story);
  const coverage = story?.coverage;
  const hasCoverage = Array.isArray(coverage) && coverage.length > 0;

  let present;
  let total;
  let absent = [];
  if (hasCoverage) {
    const summary = coverageSummary(coverage);
    present = summary.present;
    total = summary.total;
    const names = new Set();
    for (const line of coverage) {
      for (const item of asArray(line?.absent)) {
        if (item?.source_name) names.add(String(item.source_name));
      }
    }
    absent = [...names].sort((left, right) => left.localeCompare(right, "es"));
  } else {
    const sources = new Set();
    for (const article of articles) {
      const key =
        article?.source_id !== null && article?.source_id !== undefined
          ? `id:${article.source_id}`
          : `name:${article?.source_name ?? ""}`;
      sources.add(key);
    }
    present = sources.size;
    total = null;
  }

  const firstArticle = byArrival(articles)[0] ?? null;
  const first = firstArticle
    ? {
        source: String(firstArticle.source_name ?? ""),
        at: arrival(firstArticle),
      }
    : null;

  const opens = [];
  const seenOpens = new Set();
  for (const group of groups) {
    if (group.position !== 0) continue;
    if (seenOpens.has(group.source)) continue;
    seenOpens.add(group.source);
    opens.push(group.source);
  }

  let best = null;
  for (const group of groups) {
    if (group.position === null) continue;
    if (best === null || group.position < best.position) {
      best = { source: group.source, position: group.position };
    }
  }

  const changed = articles.filter(
    (article) => titleChanges(article).length > 0,
  ).length;

  return {
    present,
    total,
    absent,
    first,
    opens,
    best,
    changed,
    pieces: articles.length,
  };
}

export function sortGroups(groups, key) {
  const list = asArray(groups).slice();
  if (key === "portada") {
    return list.sort((left, right) => {
      const a = left?.position;
      const b = right?.position;
      const aHas =
        a !== null && a !== undefined && Number.isFinite(Number(a));
      const bHas =
        b !== null && b !== undefined && Number.isFinite(Number(b));
      if (aHas !== bHas) return aHas ? -1 : 1;
      if (aHas && Number(a) !== Number(b)) return Number(a) - Number(b);
      const at = timeValue(left?.arrived);
      const bt = timeValue(right?.arrived);
      if (at !== bt) {
        if (at === Number.POSITIVE_INFINITY) return 1;
        if (bt === Number.POSITIVE_INFINITY) return -1;
        return at - bt;
      }
      return 0;
    });
  }
  if (key === "medio") {
    return list.sort((left, right) =>
      String(left?.source ?? "").localeCompare(String(right?.source ?? ""), "es"),
    );
  }
  return list;
}

function needsE(name) {
  const text = normalizeComparable(name);
  return (text.startsWith("i") || text.startsWith("hi")) && !text.startsWith("hie");
}

export function sourceList(names) {
  const list = asArray(names)
    .map((name) => String(name ?? ""))
    .filter((name) => name.trim() !== "");
  if (list.length === 0) return "";
  if (list.length === 1) return list[0];
  const last = list[list.length - 1];
  const conjunction = needsE(last) ? "e" : "y";
  if (list.length === 2) return `${list[0]} ${conjunction} ${last}`;
  return `${list.slice(0, -1).join(", ")} ${conjunction} ${last}`;
}

/* ---------- HTML ---------- */

function diffHtml(before, after) {
  const entries = diffWords(before, after);
  let html = "";
  let previous = null;
  for (const entry of entries) {
    if (
      previous?.type === "del" &&
      entry.type === "ins" &&
      /[\p{L}\p{N}]$/u.test(previous.text) &&
      /^[\p{L}\p{N}]/u.test(entry.text)
    ) {
      html += " ";
    }
    if (entry.type === "same") html += esc(entry.text);
    else {
      // Los espacios de los bordes quedan fuera: ni tachados ni subrayados.
      const [, start, text, end] = entry.text.match(/^(\s*)([\s\S]*?)(\s*)$/);
      const mark = entry.type;
      html += text ? `${start}<${mark}>${esc(text)}</${mark}>${end}` : entry.text;
    }
    previous = entry;
  }
  return html;
}

function showAuthor(source, author) {
  const name = String(author ?? "").trim();
  if (!name) return false;
  if (normalizeComparable(name) === "redaccion") return false;
  const sourceText = String(source ?? "").trim();
  if (!sourceText) return bylineText("", name) !== "";
  if (bylineText(sourceText, name) === sourceText) return false;
  if (normalizeComparable(name).includes(normalizeComparable(sourceText))) {
    return false;
  }
  return true;
}

function tagText(article) {
  const label = String(article?.kind_label ?? "").trim();
  if (!label || label === "Noticia" || label === "Deportes") return "";
  return label;
}

function sideTimeHtml(article) {
  const iso = arrival(article);
  if (!iso || !validDate(iso)) return "";
  return `<time class="sm-side" datetime="${esc(iso)}" title="${esc(
    formatFullDate(iso),
  )}">${esc(clockWithDay(iso))}</time>`;
}

function positionSideHtml(article) {
  const position = article?.position;
  if (position === 0) return '<span class="sm-side">Abre portada</span>';
  if (
    position !== null &&
    position !== undefined &&
    Number.isFinite(Number(position)) &&
    Number(position) > 0
  ) {
    return `<span class="sm-side">${Number(position) + 1}.º en portada</span>`;
  }
  return "";
}

function sourceLineHtml(article, source, { includeSource, side }) {
  const parts = [];
  if (includeSource) parts.push(`<b>${esc(source)}</b>`);
  const author = String(article?.author ?? "").trim();
  if (showAuthor(source, author)) {
    parts.push(`<span class="sm-author">${esc(author)}</span>`);
  }
  const tag = tagText(article);
  if (tag) parts.push(`<span class="sm-tag">${esc(tag)}</span>`);
  if (side) parts.push(side);
  return `<p class="sm-src">${parts.join(" ")}</p>`;
}

function headlineLinkHtml(article) {
  const href = safeUrl(article?.url);
  return `<a class="sm-hl" href="${esc(href)}" target="_blank" rel="noopener">${esc(
    String(article?.title ?? ""),
  )}<span class="visually-hidden"> (se abre en otra pestaña)</span></a>`;
}

function changeHtml(change) {
  const clock = clockWithDay(change?.at);
  return `<div class="sm-change"><p class="sm-change-t"><time>${esc(
    clock,
  )}</time> cambia su titular</p><p class="sm-diff">${diffHtml(
    change?.before,
    change?.after,
  )}</p></div>`;
}

function pieceHtml(article, source) {
  const src = sourceLineHtml(article, source, {
    includeSource: false,
    side: sideTimeHtml(article),
  });
  const changes = titleChanges(article).map(changeHtml).join("");
  return `${src}${headlineLinkHtml(article)}${changes}`;
}

function leadHtml(position) {
  if (position === 0) {
    return '<span class="sm-lead"><b class="sm-open">Abre</b></span>';
  }
  if (
    position !== null &&
    position !== undefined &&
    Number.isFinite(Number(position)) &&
    Number(position) >= 0
  ) {
    return `<span class="sm-lead"><b>${Number(position) + 1}.º</b></span>`;
  }
  return '<span class="sm-lead"><span aria-hidden="true">—</span><span class="visually-hidden">Sin puesto en portada</span></span>';
}

function groupRowHtml(group, onlyChanged) {
  const main = group.main;
  const summary = String(main?.summary ?? "");
  const hasSummary = summary.trim() !== "";
  const rest = asArray(group.rest);
  const restCount = rest.length;
  let details = "";
  if (hasSummary || restCount > 0) {
    let label;
    if (hasSummary && restCount > 0) {
      label = `Entradilla y ${restCount} ${
        restCount === 1 ? "pieza más" : "piezas más"
      }`;
    } else if (hasSummary) {
      label = "Entradilla";
    } else {
      label = `${restCount} ${restCount === 1 ? "pieza más" : "piezas más"}`;
    }
    const summaryHtml = hasSummary
      ? `<p class="sm-sum">${esc(summary)}</p>`
      : "";
    const restHtml = rest
      .map(
        (article) =>
          `<div class="sm-piece">${pieceHtml(
            article,
            String(article?.source_name ?? group.source ?? ""),
          )}</div>`,
      )
      .join("");
    // Con el filtro de cambios, el desplegable que los guarda sale abierto.
    const open =
      onlyChanged && rest.some((article) => titleChanges(article).length > 0);
    details = `<details class="sm-more"${open ? " open" : ""}><summary>${esc(
      label,
    )}</summary>${summaryHtml}${restHtml}</details>`;
  }
  const mainChanges = titleChanges(main).map(changeHtml).join("");
  const src = sourceLineHtml(main, group.source, {
    includeSource: true,
    side: sideTimeHtml(main),
  });
  return `<li class="sm-row">${leadHtml(group.position)}<div class="sm-body">${src}${headlineLinkHtml(
    main,
  )}${mainChanges}${details}</div></li>`;
}

function widthLabel(minutes) {
  if (minutes % 1440 === 0) {
    const days = minutes / 1440;
    return days === 1 ? "cada día" : `cada ${days} días`;
  }
  if (minutes === 30) return "cada media hora";
  const hours = minutes / 60;
  if (hours === 1) return "cada hora";
  if (Number.isInteger(hours)) return `cada ${hours} horas`;
  return `cada ${minutes} minutos`;
}

function roundPercent(value) {
  return Math.round(value * 100) / 100;
}

function axisHtml(buckets) {
  const bars = buckets.bars;
  if (bars.length === 0) {
    return '<div class="sm-axis" aria-hidden="true"></div>';
  }
  const firstDay = dayKey(bars[0].from);
  const lastDay = dayKey(bars[bars.length - 1].to);
  const crosses = Boolean(firstDay) && Boolean(lastDay) && firstDay !== lastDay;
  const candidates = [];

  for (let index = 0; index < bars.length; index += 1) {
    const start = bars[index].from;
    const date = validDate(start);
    if (!date) continue;
    const parts = madridParts(date);
    let label = "";
    if (buckets.minutes >= 1440) {
      label = formatShortDay(start);
    } else if (parts.minute === 0) {
      if (parts.hour === 0 && crosses) label = formatShortDay(start);
      else label = `${parts.hour} h`;
    }
    if (!label) continue;
    candidates.push({
      left: (index / bars.length) * 100,
      label,
    });
  }

  let ticks = candidates;
  if (candidates.length > 8) {
    const step = Math.ceil(candidates.length / 8);
    ticks = candidates.filter((_, index) => index % step === 0);
  }

  const spans = ticks
    .map(
      (tick) =>
        `<span style="left:min(${roundPercent(tick.left)}%, 100% - ${tick.label.length}ch)">${esc(
          tick.label,
        )}</span>`,
    )
    .join("");
  return `<div class="sm-axis" aria-hidden="true">${spans}</div>`;
}

/** Tramo de una barra: «12:30 – 13:00», «21 dic, 18:00 – 21:00», «21 dic» o «21 dic – 22 dic». */
function rangeText(bar, minutes, showDay) {
  if (minutes >= 1440) {
    const first = formatShortDay(bar.from);
    const last = formatShortDay(new Date(timeValue(bar.to) - 1).toISOString());
    return first === last ? first : `${first} – ${last}`;
  }
  const hours = `${formatClock(bar.from)} – ${formatClock(bar.to)}`;
  return showDay ? `${formatShortDay(bar.from)}, ${hours}` : hours;
}

/** Medios por orden alfabético: primero la prensa general y detrás la deportiva. */
function orderedNames(sources, sportsIds) {
  const names = new Map(sources.map((source) => [source.name, sportsIds.has(source.id)]));
  return [...names]
    .sort(
      ([left, leftSports], [right, rightSports]) =>
        Number(leftSports) - Number(rightSports) || left.localeCompare(right, "es"),
    )
    .map(([name]) => name);
}

/** Líneas del aviso de una columna: una por hora de llegada, o una sola sin hora si hay demasiadas. */
export function batchLines(bar, minutes, sportsIds = new Set()) {
  const line = (clock, sources) => ({
    clock,
    sources: `${sourceList(orderedNames(sources, sportsIds))}.`,
  });
  if (minutes >= 1440 || bar.batches.length > MAX_BATCHES) {
    return [line("", bar.batches.flatMap((batch) => batch.sources))];
  }
  return bar.batches.map((batch) => line(batch.clock, batch.sources));
}

function chartHtml(buckets, sportsIds) {
  const max = Math.max(...buckets.bars.map((bar) => bar.count), 1);
  const showDay = new Set(buckets.bars.map((bar) => dayKey(bar.from))).size > 1;
  const cols = buckets.bars
    .map((bar) => {
      if (bar.count === 0) return '<span class="sm-col sm-col-empty"></span>';
      const range = rangeText(bar, buckets.minutes, showDay);
      const countText = `${bar.count} ${bar.count === 1 ? "pieza" : "piezas"}`;
      const lines = batchLines(bar, buckets.minutes, sportsIds);
      const spoken = lines
        .map((line) => (line.clock ? `${line.clock}: ${line.sources}` : line.sources))
        .join(" ");
      const label = `${range}, ${countText}. ${spoken}`;
      const height = Math.max(6, Math.round((bar.count / max) * 100));
      return `<button type="button" class="sm-col" aria-describedby="sm-tip" aria-label="${esc(
        label,
      )}" data-range="${esc(range)}" data-count="${esc(
        countText,
      )}" data-lines="${esc(
        JSON.stringify(lines),
      )}"><span style="height:${height}%"></span></button>`;
    })
    .join("");

  return `<figure class="sm-chart" style="--bars:${buckets.bars.length}"><figcaption>Piezas llegadas ${esc(
    widthLabel(buckets.minutes),
  )}</figcaption><div class="sm-cols">${cols}</div>${axisHtml(
    buckets,
  )}<div class="sm-tip" id="sm-tip" role="tooltip" hidden></div></figure>`;
}

function timelineRowsHtml(events) {
  if (events.length === 0) return "";
  const days = new Set();
  for (const event of events) {
    const key = dayKey(event.at);
    if (key) days.add(key);
  }
  const showDays = days.size > 1;

  let previousDay = null;
  let previousClock = null;
  let lastHeader = null;
  const rows = [];

  for (const event of events) {
    const key = dayKey(event.at);
    const clock = formatClock(event.at);
    if (showDays && key && key !== lastHeader) {
      rows.push(`<li class="sm-day">${esc(formatLongDay(event.at))}</li>`);
      lastHeader = key;
    }
    const repeated = Boolean(
      key && key === previousDay && clock && clock === previousClock,
    );
    const lead = !clock
      ? '<time class="sm-lead"></time>'
      : repeated
        ? `<time class="sm-lead"><span class="visually-hidden">${esc(
            clock,
          )}</span></time>`
        : `<time class="sm-lead">${esc(clock)}</time>`;

    if (event.type === "piece") {
      const article = event.article;
      const source = String(article?.source_name ?? "");
      const src = sourceLineHtml(article, source, {
        includeSource: true,
        side: positionSideHtml(article),
      });
      rows.push(
        `<li class="sm-row">${lead}<div class="sm-body">${src}${headlineLinkHtml(
          article,
        )}</div></li>`,
      );
    } else {
      const source = String(event.article?.source_name ?? "");
      rows.push(
        `<li class="sm-row sm-row-change">${lead}<div class="sm-body"><p class="sm-change-t"><b>${esc(
          source,
        )}</b> cambia su titular</p><p class="sm-diff">${diffHtml(
          event.before,
          event.after,
        )}</p></div></li>`,
      );
    }

    previousDay = key || null;
    previousClock = clock || null;
  }

  const visible = rows.slice(0, TIMELINE_ROWS).join("");
  const hidden = rows.slice(TIMELINE_ROWS);
  const list = `<ol class="sm-rows sm-timeline">${visible}</ol>`;
  if (hidden.length === 0) return list;
  return `${list}<details class="sm-later"><summary>Ver el resto de la cronología</summary><ol class="sm-rows sm-timeline">${hidden.join("")}</ol></details>`;
}

function hourListHtml(story, onlyChanged, sportsIds) {
  const articles = asArray(story?.articles);
  const events = timeline(story);
  const visible = onlyChanged
    ? events.filter((event) => event.type === "change")
    : events;
  let chart = "";
  if (!onlyChanged) {
    const buckets = arrivalBuckets(articles);
    if (buckets) chart = chartHtml(buckets, sportsIds);
  }
  if (visible.length === 0) return chart;
  return `${chart}${timelineRowsHtml(visible)}`;
}

/** `sportsIds`: identificadores de los medios deportivos, que en la gráfica van detrás. */
export function listHtml(story, key, onlyChanged = false, sportsIds = new Set()) {
  const articles = asArray(story?.articles);
  if (articles.length === 0) return "";
  if (key === "hora") return hourListHtml(story, Boolean(onlyChanged), sportsIds);
  const sortKey = key === "medio" ? "medio" : "portada";
  let groups = sortGroups(mediaGroups(story), sortKey);
  if (onlyChanged) groups = groups.filter((group) => group.changes > 0);
  if (groups.length === 0) return "";
  return `<ol class="sm-rows">${groups
    .map((group) => groupRowHtml(group, onlyChanged))
    .join("")}</ol>`;
}

/** Hora de hoy («12:27») o, de otro día, con la fecha delante («21 dic, 12:27»). */
function clockWithDay(iso) {
  const date = validDate(iso);
  if (!date) return "";
  const today = dayKey(new Date());
  const clock = formatClock(iso);
  if (dayKey(iso) === today) return clock;
  return `${formatShortDay(iso)}, ${clock}`;
}

function factsPanelHtml(data) {
  const rows = [];
  if (data.total === null || data.total === undefined) {
    rows.push(
      `<div><dt>La dan</dt><dd><b>${data.present}</b> ${data.present === 1 ? "medio" : "medios"}</dd></div>`,
    );
  } else {
    rows.push(
      `<div><dt>La dan</dt><dd><b>${data.present}</b> de ${data.total} medios</dd></div>`,
    );
  }
  if (data.first?.at) {
    rows.push(
      `<div><dt>Primera en llegar</dt><dd><b>${esc(
        clockWithDay(data.first.at),
      )}</b> ${esc(data.first.source)}</dd></div>`,
    );
  }
  if (data.opens.length === 1) {
    rows.push(
      `<div><dt>Abre portada</dt><dd><b class="sm-name">${esc(
        data.opens[0],
      )}</b></dd></div>`,
    );
  } else if (data.opens.length > 1) {
    rows.push(
      `<div><dt>Abre portada</dt><dd><b>${data.opens.length}</b> medios: ${esc(
        sourceList(data.opens),
      )}</dd></div>`,
    );
  } else if (data.best) {
    rows.push(
      `<div><dt>Mejor puesto</dt><dd><b>${
        data.best.position + 1
      }.º</b> ${esc(data.best.source)}</dd></div>`,
    );
  }
  if (data.changed > 0) {
    rows.push(
      `<div><dt>Titulares cambiados</dt><dd><b>${data.changed}</b> de ${data.pieces}</dd></div>`,
    );
  }
  const absent = data.absent.length
    ? `<p class="sm-absent"><b>No la dan:</b> ${esc(
        sourceList(data.absent),
      )}.</p>`
    : "";
  if (rows.length === 0 && !absent) return "";
  return `<aside class="sm-facts" aria-label="Datos de la cobertura"><dl>${rows.join(
    "",
  )}</dl>${absent}</aside>`;
}

function wordsPanelHtml(words, totalMedia) {
  if (words.length < 2) return "";
  const total = Math.max(1, totalMedia);
  const items = words
    .map((word) => {
      const count = word.sources.length;
      const width = Math.min(100, Math.round((count / total) * 100));
      return `<details class="sm-word"><summary><span class="sm-word-t">«${esc(
        word.label,
      )}»</span> <span class="sm-word-n">${count} de ${totalMedia}</span> <span class="sm-track" aria-hidden="true"><span style="width:${width}%"></span></span></summary><p>${esc(
        sourceList(word.sources),
      )}</p></details>`;
    })
    .join("");
  return `<aside class="sm-words" aria-labelledby="sm-words-title"><h3 id="sm-words-title">Las palabras del titular</h3><p class="sm-note">En el titular de cada medio.</p>${items}</aside>`;
}

export function storyMediaHtml(story) {
  const articles = asArray(story?.articles);
  if (articles.length === 0) return "";

  const data = facts(story);
  const groups = mediaGroups(story);
  const headlines = groups.map((group) => ({
    source: group.source,
    title: String(group.main?.title ?? ""),
  }));
  const entities = articles.flatMap((article) => asArray(article?.entities));
  const words = titleKeywords(headlines, entities);
  const wordsHtml = wordsPanelHtml(words, groups.length);
  const onlyLabel =
    data.changed > 0
      ? '<label class="sm-only"><input type="checkbox"> Solo titulares cambiados</label>'
      : "";

  return `<section class="sm" aria-labelledby="sm-title">
  <h2 id="sm-title" class="visually-hidden">Titulares por medio</h2>
  ${factsPanelHtml(data)}
  <div class="sm-main">
    ${articles.length === 1 ? "" : `<div class="sm-bar">
      <div class="sm-tabs" role="group" aria-label="Ordenar titulares">
        <button type="button" data-sort="portada" aria-pressed="true">Por puesto en portada</button>
        <button type="button" data-sort="hora" aria-pressed="false">Por hora</button>
        <button type="button" data-sort="medio" aria-pressed="false">Por medio</button>
      </div>
      ${onlyLabel}
    </div>`}
    <div class="sm-list" aria-live="off">${listHtml(
      story,
      "portada",
      false,
    )}</div>
  </div>
  ${wordsHtml}
</section>`;
}
