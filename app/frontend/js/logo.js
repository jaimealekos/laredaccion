/** Animación del logotipo: la escena está en css/logo.css; aquí se decide cuándo empieza. Solo en «Acerca de». */

const PLAYING = "is-playing";
const SCENE_END = "laredaccion-tilde";

/** Reproduce la escena una vez, entera. Si ya está en marcha, no la interrumpe. Con movimiento reducido, nada. */
export function playLogo(svg) {
  if (globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  svg.classList.add(PLAYING);
}

/** Prepara el logotipo de `trigger`: la escena empieza al pasar el puntero y se puede repetir. */
export function setupLogo(trigger) {
  const svg = trigger.querySelector(".logo");
  svg.addEventListener("animationend", (event) => {
    if (event.animationName === SCENE_END) svg.classList.remove(PLAYING);
  });
  trigger.addEventListener("pointerenter", (event) => {
    if (event.pointerType !== "touch") playLogo(svg);
  });
}
