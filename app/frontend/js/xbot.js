/* Bot de X: estado, pistas de credenciales y cola. Lógica pura. */

const STATUS_LABELS = new Map([
  ["pending", "Pendiente"],
  ["sent", "Enviado"],
  ["failed", "Fallido"],
  ["discarded", "Descartado"],
]);

export const X_CREDENTIAL_FIELDS = [
  "api_key",
  "api_secret",
  "access_token",
  "access_secret",
];

/** Estado visible del bot. */
export function botStatus(data) {
  if (!data?.has_credentials) return "Desactivado: faltan las credenciales";
  return data.active ? "Activo" : "Desactivado";
}

/** Pista de una credencial guardada; nunca el valor. */
export function credentialHint(hints, field) {
  const hint = hints?.[field];
  return hint ? `Guardada ··${hint}` : "Sin guardar";
}

/** Rótulo de un estado de la cola. */
export function queueStatusLabel(status) {
  return STATUS_LABELS.get(status) ?? String(status ?? "");
}

/** Clase del chip de estado de la cola. */
export function queueStatusClass(status) {
  if (status === "sent") return "badge badge-dot badge-ok";
  if (status === "pending") return "badge badge-dot badge-warn";
  return "badge badge-dot";
}

/** Límite diario válido (entero 0..1000), o null si no lo es. */
export function dailyLimitValue(value) {
  if (value === null || value === undefined || String(value).trim() === "") {
    return null;
  }
  const number = Number(value);
  if (!Number.isInteger(number) || number < 0 || number > 1000) return null;
  return number;
}

/** Mínimo de medios para tuitear una noticia: entero de 1 a 100, o null. */
export function storyMinValue(value) {
  const number = dailyLimitValue(value);
  return number !== null && number >= 1 && number <= 100 ? number : null;
}

/** Cuerpo de `PUT /x`: solo los campos escritos y el límite convertido. */
export function xFormPayload({
  apiKey = "",
  apiSecret = "",
  accessToken = "",
  accessSecret = "",
  dailyLimit = "",
} = {}) {
  const body = {};
  const values = {
    api_key: apiKey,
    api_secret: apiSecret,
    access_token: accessToken,
    access_secret: accessSecret,
  };
  for (const [field, value] of Object.entries(values)) {
    const text = String(value ?? "").trim();
    if (text) body[field] = text;
  }
  const limit = dailyLimitValue(dailyLimit);
  if (limit !== null) body.daily_limit = limit;
  return body;
}
