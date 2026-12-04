/* Funciones puras del archivo de portadas: agrupar fotos por día y horas. */

const MADRID = "Europe/Madrid";

const DAY_KEY = new Intl.DateTimeFormat("en-GB", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  timeZone: MADRID,
});

const LONG_DATE = new Intl.DateTimeFormat("es-ES", {
  dateStyle: "full",
  timeZone: MADRID,
});

const HOUR = new Intl.DateTimeFormat("es-ES", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: MADRID,
});

const SNAPSHOT_HOURS = [2, 8, 14, 20];

/** Horas de foto como se muestran: «02:00», «08:00»… */
export const SNAPSHOT_LABELS = SNAPSHOT_HOURS.map((hour) => `${String(hour).padStart(2, "0")}:00`);

const CLOCK_PARTS = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: MADRID,
});

function validDate(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

function dayKey(date) {
  const parts = DAY_KEY.formatToParts(date);
  const pick = (type) => parts.find((part) => part.type === type)?.value ?? "";
  return `${pick("year")}-${pick("month")}-${pick("day")}`;
}

export function archiveDayKey(iso) {
  const date = validDate(iso);
  return date ? dayKey(date) : "";
}

export function archiveDateLabel(iso) {
  const date = validDate(iso);
  return date ? LONG_DATE.format(date) : "";
}

export function archiveTimeLabel(iso) {
  const date = validDate(iso);
  return date ? HOUR.format(date) : "";
}

/** Próxima hora de foto (02, 08, 14 o 20) en Madrid, como «HH:00». */
export function nextSnapshotHour(now = new Date()) {
  const date = now instanceof Date ? now : new Date(now);
  if (Number.isNaN(date.getTime())) return "";
  const parts = CLOCK_PARTS.formatToParts(date);
  const pick = (type) => parts.find((part) => part.type === type)?.value ?? "0";
  const minutes = Number(pick("hour")) * 60 + Number(pick("minute"));
  const next = SNAPSHOT_HOURS.find((hour) => hour * 60 > minutes);
  const chosen = next ?? SNAPSHOT_HOURS[0];
  return `${String(chosen).padStart(2, "0")}:00`;
}

/**
 * Agrupa fotos por día de Madrid, de lo más reciente a lo más antiguo.
 * Devuelve [{key, label, items}] con los items también ordenados.
 */
export function groupArchiveByDay(items) {
  const list = Array.isArray(items) ? items : [];
  const groups = new Map();
  const ordered = list
    .filter((item) => validDate(item?.slot))
    .sort((a, b) => new Date(b.slot) - new Date(a.slot));

  for (const item of ordered) {
    const key = archiveDayKey(item.slot);
    if (!groups.has(key)) {
      groups.set(key, {
        key,
        label: archiveDateLabel(item.slot),
        items: [],
      });
    }
    groups.get(key).items.push(item);
  }

  return [...groups.values()];
}

const DAY_KEY_RE = /^\d{4}-\d{2}-\d{2}$/;

function dayLabelFromKey(key) {
  const date = new Date(`${key}T12:00:00Z`);
  return Number.isNaN(date.getTime()) ? key : LONG_DATE.format(date);
}

/**
 * Días marcables del calendario: los que tienen fotos y los que tienen resumen.
 * Devuelve [{key, label, items, hasPhotos, hasDigest}] de más reciente a más antiguo.
 */
export function archiveCalendarDays(items, digests) {
  const groups = new Map();
  for (const day of groupArchiveByDay(items)) {
    groups.set(day.key, { ...day, hasPhotos: day.items.length > 0, hasDigest: false });
  }
  for (const digest of Array.isArray(digests) ? digests : []) {
    const key = String(digest?.day ?? "");
    if (!DAY_KEY_RE.test(key)) continue;
    const entry =
      groups.get(key) ?? { key, label: dayLabelFromKey(key), items: [], hasPhotos: false };
    entry.hasDigest = true;
    groups.set(key, entry);
  }
  return [...groups.values()].sort((a, b) => b.key.localeCompare(a.key));
}

const MONTH_LABEL = new Intl.DateTimeFormat("es-ES", { month: "long", year: "numeric", timeZone: "UTC" });

/** Año y mes (1-12) de una clave «AAAA-MM-DD». */
export function monthOfKey(key) {
  const match = /^(\d{4})-(\d{2})-\d{2}$/.exec(String(key ?? ""));
  return match ? { year: Number(match[1]), month: Number(match[2]) } : null;
}

/** «diciembre de 2026». */
export function monthLabel(year, month) {
  return MONTH_LABEL.format(new Date(Date.UTC(year, month - 1, 1)));
}

/** Mes anterior o siguiente: shiftMonth(2026, 1, -1) → {year: 2025, month: 12}. */
export function shiftMonth(year, month, delta) {
  const index = year * 12 + (month - 1) + delta;
  return { year: Math.floor(index / 12), month: (index % 12) + 1 };
}

/**
 * Semanas del mes, de lunes a domingo: cada casilla es {key, day} o null
 * fuera del mes.
 */
export function monthGrid(year, month) {
  const first = new Date(Date.UTC(year, month - 1, 1));
  const days = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const lead = (first.getUTCDay() + 6) % 7;
  const cells = Array.from({ length: lead }, () => null);
  for (let day = 1; day <= days; day += 1) {
    const key = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
    cells.push({ key, day });
  }
  while (cells.length % 7 !== 0) cells.push(null);
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}
