/* «Qué ha cambiado» en una historia: giro (hecho nuevo) o subida de portadas. */

import { escapeHtml as esc } from "./format.js";

/** Cambio válido de la historia, o null. */
export function storyChange(story) {
  const change = story?.cambio;
  if (change?.tipo === "giro") {
    const text = typeof change.texto === "string" ? change.texto.trim() : "";
    return text ? { kind: "turn", text, at: change.at ?? null } : null;
  }
  if (change?.tipo === "sube") {
    const { portadas, antes } = change;
    if (!Number.isInteger(portadas) || !Number.isInteger(antes) || portadas <= antes) return null;
    return { kind: "rise", text: `de ${antes} a ${portadas} portadas en unas horas`, at: change.at ?? null };
  }
  return null;
}

/** Hora del giro en milisegundos, o null si no hay giro o su hora no es válida. */
export function turnTime(story) {
  const change = storyChange(story);
  if (change?.kind !== "turn") return null;
  const at = Date.parse(change.at ?? "");
  return Number.isNaN(at) ? null : at;
}

/** Atributo para que el registro de lectura sepa cuándo fue el giro. */
export function turnAttribute(story) {
  const at = turnTime(story);
  return at === null ? "" : ` data-turn="${at}"`;
}

export function changeHtml(story) {
  const change = storyChange(story);
  if (!change) return "";
  const label = change.kind === "turn" ? "Novedad" : "Sube";
  return `<p class="story-change change-${change.kind}"><span class="change-label">${label}:</span> ${esc(change.text)}</p>`;
}
