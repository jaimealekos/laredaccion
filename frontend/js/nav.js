/* Funciones puras de la barra de pestañas: qué sale según la sesión y el rol. */

export const BUILTIN_VIEW_KEYS = ["general", "deportes", "para-mi"];

/**
 * Pestañas de la barra. `left` va antes del grupo derecho y `right` empieza en
 * Archivo (que se empuja a la derecha). Sin sesión no hay «Para mí», ni vistas
 * propias, ni «+»; en lugar de «Ajustes» sale «Entrar».
 */
export function tabItems({ views = [], user = null, aiEnabled = true } = {}) {
  const list = Array.isArray(views) ? views : [];
  const byKey = new Map(list.map((view) => [view.key, view]));
  const viewItem = (key) => {
    const view = byKey.get(key);
    return view ? { kind: "view", key: view.key, name: view.name } : null;
  };

  const left = [];
  const add = (item) => {
    if (item) left.push(item);
  };

  add(viewItem("general"));
  left.push({ kind: "papers", label: "Periódicos" });
  add(viewItem("deportes"));
  left.push({ kind: "page", page: "opinion", label: "Opinión" });

  if (user) {
    left.push({ kind: "separator" });
    add(viewItem("para-mi"));
    left.push({ kind: "separator" });
    for (const view of list) {
      if (!BUILTIN_VIEW_KEYS.includes(view.key)) {
        left.push({ kind: "view", key: view.key, name: view.name });
      }
    }
    left.push({ kind: "add", disabled: !aiEnabled });
  }

  const right = [
    { kind: "page", page: "archivo", label: "Archivo" },
    { kind: "page", page: "ranking", label: "Ranking" },
    { kind: "separator" },
    { kind: "page", page: "resumen", label: "Resumen" },
    { kind: "separator" },
  ];

  if (user?.is_admin) {
    right.push({ kind: "page", page: "estado", label: "Estado" });
    right.push({ kind: "separator" });
  }

  right.push(
    user
      ? { kind: "page", page: "ajustes", label: "Ajustes" }
      : { kind: "page", page: "entrar", label: "Entrar" },
  );

  return { left, right };
}
