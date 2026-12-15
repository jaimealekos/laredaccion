/* Lógica pura de la API pública: formulario, ejemplos y accesos. */

export const CLIENT_STATUSES = [
  { value: "pending", label: "Pendiente" },
  { value: "approved", label: "Aprobada" },
  { value: "rejected", label: "Rechazada" },
  { value: "revoked", label: "Revocada" },
];

const STATUS_LABELS = new Map(
  CLIENT_STATUSES.map((status) => [status.value, status.label]),
);

/** Rótulo de estado de una solicitud; un valor desconocido se deja tal cual. */
export function statusLabel(status) {
  return STATUS_LABELS.get(status) ?? String(status ?? "");
}

/** Primer problema del formulario de solicitud, o null si vale. */
export function requestProblem({ name, email, purpose } = {}) {
  const person = String(name ?? "").trim();
  const address = String(email ?? "").trim();
  const reason = String(purpose ?? "").trim();
  if (person.length < 2 || person.length > 80) {
    return {
      field: "name",
      message: "El nombre debe tener entre 2 y 80 caracteres.",
    };
  }
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(address)) {
    return { field: "email", message: "Escribe un correo válido, p. ej. ana@gmail.com." };
  }
  if (reason.length < 10 || reason.length > 1000) {
    return {
      field: "purpose",
      message: "Cuenta para qué la quieres (entre 10 y 1000 caracteres).",
    };
  }
  return null;
}

/** Ejemplos de uso con la dirección del sitio en el que se abre la página. */
export function apiExamples(origin = "") {
  const root = String(origin ?? "").replace(/\/+$/, "");
  return {
    stories: `curl -H "X-API-Key: …" "${root}/api/public/v1/stories?q=…"`,
    rss: `${root}/api/public/v1/rss?key=…`,
  };
}

/** Solicitudes con las pendientes primero y, dentro de cada grupo, las nuevas. */
export function sortClients(items) {
  const list = Array.isArray(items) ? [...items] : [];
  return list.sort((left, right) => {
    const pending = Number(right?.status === "pending") - Number(left?.status === "pending");
    if (pending !== 0) return pending;
    return String(right?.created_at ?? "").localeCompare(
      String(left?.created_at ?? ""),
    );
  });
}

/** Texto del aviso al aprobar: la clave no se vuelve a mostrar. */
export function approvalNote(emailed) {
  return `Guárdala ahora: no se vuelve a mostrar.${emailed ? " Enviada por correo." : ""}`;
}
