/* Lógica pura de Administración → Proxy y del modo de descarga por medio. */

/** Modos de descarga de un medio, con la etiqueta del selector. */
export const PROXY_MODES = [
  { value: "direct", label: "Directa" },
  { value: "auto", label: "Automática" },
  { value: "always", label: "Siempre por proxy" },
];

const MODE_LABELS = new Map(PROXY_MODES.map((mode) => [mode.value, mode.label]));

/** Etiqueta del selector de descarga; un valor desconocido se trata como automático. */
export function proxyModeLabel(value) {
  return MODE_LABELS.get(value) ?? MODE_LABELS.get("auto");
}

const HOUR = new Intl.DateTimeFormat("es-ES", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

function timestamp(value) {
  const date = value ? new Date(value) : null;
  return date && !Number.isNaN(date.getTime()) ? date : null;
}

/** ¿La descarga de este medio pasa ahora por el proxy? */
export function proxyActive(source, nowMs = Date.now()) {
  if (!source) return false;
  if (source.proxy_mode === "always") return true;
  const until = timestamp(source.proxy_until);
  return Boolean(until && until.getTime() > nowMs);
}

/** Etiqueta pequeña de Estado junto al nombre del medio: «proxy» o «». */
export function proxyTagText(source, nowMs = Date.now()) {
  return proxyActive(source, nowMs) ? "proxy" : "";
}

/** Etiqueta de Periódicos: «Por proxy hasta las HH:MM» mientras siga vigente. */
export function proxyUntilText(proxyUntil, nowMs = Date.now()) {
  const until = timestamp(proxyUntil);
  if (!until || until.getTime() <= nowMs) return "";
  return `Por proxy hasta las ${HOUR.format(until)}`;
}

/** ¿Hay un proxy configurado y activo? */
export function proxyReady(proxy) {
  return Boolean(proxy?.url) && proxy.enabled === true;
}

/** Nota de Periódicos cuando no hay proxy utilizable. */
export function proxyMissingNote(proxy) {
  return proxyReady(proxy)
    ? ""
    : 'Sin proxy configurado: "Automática" descarga directa';
}

/** Leyenda de la franja de 24 h del Monitor. */
export function timelineLegend() {
  return "verde correcta · rojo fallo · ámbar vacía · marca azul: por proxy";
}

/** Clase extra de una celda de la franja cuando el intento llegó por el proxy. */
export function proxyCellClass(attempt) {
  return attempt?.proxy === true ? " is-proxy" : "";
}

/** Estado visible de la contraseña guardada del proxy: {configured, text}. */
export function proxyPasswordState(proxy) {
  const configured = Boolean(proxy?.has_password);
  const hint = String(proxy?.password_hint ?? "").trim();
  const suffix = hint ? ` ··${hint}` : "";
  return {
    configured,
    text: configured ? `Guardada${suffix}` : "Sin contraseña",
  };
}

/** Texto del resultado de «Probar»: «Funciona · 85 ms» o el error. */
export function proxyTestText(result) {
  if (result?.ok) {
    const ms = Number(result.latency_ms);
    return Number.isFinite(ms) && ms >= 0 ? `Funciona · ${Math.round(ms)} ms` : "Funciona";
  }
  const error = String(result?.error ?? "").trim();
  return error || "El proxy no responde";
}

/**
 * Valida la dirección del proxy en el cliente: esquema http(s), host y puerto,
 * y sin usuario ni contraseña en la URL. Devuelve {url} o {error}.
 */
export function proxyUrlInput(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return { error: "Escribe la dirección del proxy." };
  if (/\s/.test(text)) return { error: "La dirección no puede tener espacios." };
  let parsed;
  try {
    parsed = new URL(text);
  } catch {
    return { error: "Escribe una dirección válida, p. ej. https://host:8080." };
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { error: "La dirección tiene que empezar por http:// o https://." };
  }
  if (parsed.username || parsed.password) {
    return {
      error: "No pongas usuario ni contraseña en la dirección; hay campos aparte.",
    };
  }
  if (!parsed.hostname) {
    return { error: "Escribe una dirección válida, p. ej. https://host:8080." };
  }
  if (!parsed.port) {
    return { error: "La dirección tiene que incluir el puerto, p. ej. https://host:8080." };
  }
  const port = Number(parsed.port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    return { error: "El puerto tiene que estar entre 1 y 65535." };
  }
  return { url: text };
}
