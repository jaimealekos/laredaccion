/* Funciones puras de la barra de pestañas, igual para todos con sesión o sin ella. */

/**
 * Pestañas de la barra. `left` lleva las secciones y, tras el único separador, Periódicos;
 * `right` se empuja a la derecha. No hay enlace para entrar: el único usuario es el
 * administrador, que entra por `#/entrar` y tiene lo suyo en `adminmenu.js`.
 */
export function tabItems({ views = [], thermometer = false } = {}) {
  const list = Array.isArray(views) ? views : [];
  const viewItem = (key) => {
    const view = list.find((item) => item.key === key);
    return view ? { kind: "view", key: view.key, name: view.name } : null;
  };
  const page = (name, label) => ({ kind: "page", page: name, label });

  const left = [
    viewItem("general"),
    viewItem("nacional"),
    viewItem("internacional"),
    viewItem("deportes"),
    page("opinion", "Opinión"),
    page("editorial", "Editorial"),
    ...(thermometer ? [page("termometro", "Termómetro")] : []),
    { kind: "separator" },
    { kind: "papers", label: "Periódicos" },
  ].filter(Boolean);

  const right = [page("archivo", "Archivo"), page("resumen", "Resumen"), page("acerca", "Acerca de")];

  return { left, right };
}
