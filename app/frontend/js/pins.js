/* Estado puro de los avisos de medios que se fijan al hacer clic. */

/** Alterna el aviso fijado: el mismo objetivo lo cierra; otro lo sustituye. */
export function togglePinned(pinned, target) {
  return pinned !== null && pinned === target ? null : target;
}

export function isPinned(pinned, target) {
  return pinned !== null && pinned === target;
}
