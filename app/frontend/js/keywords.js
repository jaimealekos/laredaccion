/* Palabras del titular: candidatas compartidas entre medios. Lógica pura. */

/** Palabras vacías del castellano, agrupadas por clases. */
export const STOPWORDS = [
  // Artículos
  "el", "la", "lo", "los", "las", "un", "una", "unos", "unas",
  // Preposiciones
  "a", "al", "ante", "bajo", "con", "contra", "de", "del", "desde",
  "durante", "en", "entre", "hacia", "hasta", "mediante", "para", "por",
  "según", "sin", "sobre", "tras", "versus", "vía",
  // Conjunciones
  "y", "e", "o", "u", "ni", "que", "pero", "sino", "aunque", "porque",
  "como", "cuando", "donde", "mientras", "si", "pues",
  // Pronombres
  "yo", "tú", "él", "ella", "nosotros", "nosotras", "vosotros",
  "vosotras", "ellos", "ellas", "me", "te", "se", "nos", "os", "le",
  "les", "mí", "ti", "sí", "consigo", "quien", "quienes", "cual",
  "cuales", "cuyo", "cuya", "cuyos", "cuyas", "algo", "alguien", "nada",
  "nadie",
  // Demostrativos
  "este", "esta", "estos", "estas", "ese", "esa", "esos", "esas",
  "aquel", "aquella", "aquellos", "aquellas", "esto", "eso", "aquello",
  "tal", "tales",
  // Posesivos
  "mi", "mis", "tu", "tus", "su", "sus", "nuestro", "nuestra",
  "nuestros", "nuestras", "vuestro", "vuestra", "vuestros", "vuestras",
  // Cuantificadores
  "todo", "toda", "todos", "todas", "mucho", "mucha", "muchos",
  "muchas", "poco", "poca", "pocos", "pocas", "bastante", "bastantes",
  "demasiado", "demasiada", "demasiados", "demasiadas", "más", "menos",
  "varios", "varias", "alguno", "alguna", "algunos", "algunas",
  "ninguno", "ninguna", "ningunos", "ningunas", "otro", "otra", "otros",
  "otras", "cada", "cualquier", "cualesquiera", "ambos", "ambas",
  "sendos", "sendas", "tan", "tanto", "tanta", "tantos", "tantas",
  // Adverbios comunes
  "no", "sí", "ya", "aún", "aun", "también", "tampoco", "siempre",
  "nunca", "jamás", "aquí", "allí", "allá", "acá", "ahora", "antes",
  "después", "luego", "pronto", "tarde", "bien", "mal", "mejor", "peor",
  "muy", "casi", "solo", "sólo", "únicamente", "además", "encima",
  "debajo", "delante", "detrás", "dentro", "fuera", "cerca", "lejos",
  "así", "entonces", "cómo", "cuán", "cuánto", "cuánta", "cuántos",
  "cuántas", "quizá", "quizás", "acaso", "incluso", "inclusive",
  "excepto", "salvo", "aproximadamente", "apenas", "justo",
  "exactamente", "finalmente", "casi", "también", "mientras",
  // Formas corrientes de ser, estar, haber, tener, hacer, ir, poder,
  // deber, querer y dar
  "es", "son", "era", "eran", "fue", "fueron", "ser", "siendo", "sido",
  "sea", "sean", "será", "serán", "sería", "serían", "estar", "está", "están", "estaba", "estaban", "estuvo",
  "estuvieron", "estando", "estado", "ha", "han", "hay", "había",
  "habían", "hubo", "hubieron", "haber", "habiendo", "habido", "he",
  "has", "hemos", "habéis", "tiene", "tienen", "tenía", "tenían",
  "tuvo", "tuvieron", "tener", "teniendo", "tenido", "tengo", "tienes",
  "tenemos", "tenéis", "hace", "hacen", "hacía", "hacían", "hizo",
  "hicieron", "hacer", "haciendo", "hecho", "hago", "haces", "hacemos",
  "hacéis", "va", "van", "iba", "iban", "ir", "yendo", "ido", "voy",
  "vas", "vamos", "vais", "puede", "pueden", "podía", "podían", "pudo",
  "pudieron", "poder", "pudiendo", "podido", "puedo", "puedes",
  "podemos", "podéis", "debe", "deben", "debía", "debían", "debió",
  "debieron", "deber", "debiendo", "debido", "debo", "debes", "debemos",
  "debéis", "quiere", "quieren", "quería", "querían", "quiso",
  "quisieron", "querer", "queriendo", "querido", "quiero", "quieres",
  "queremos", "queréis", "da", "dan", "daba", "daban", "dio", "dieron",
  "dar", "dando", "dado", "doy", "das", "damos", "dais",
  // Verbos auxiliares y de apoyo, que solos no dicen nada
  "deja", "dejan", "dejó", "dejar", "queda", "quedan", "quedó", "quedar",
  "llega", "llegan", "llegó", "llegar", "vuelve", "vuelven", "volvió",
  "volver", "sigue", "siguen", "seguir", "pasa", "pasan", "pasó", "pasar",
  "pone", "ponen", "puso", "poner", "lleva", "llevan", "llevó", "llevar",
  "decir", "decirlo", "saber", "sabe", "ver", "sitúa", "sitúan",
  // Verbos de declaración de los titulares
  "dice", "dicen", "dijo", "dijeron", "asegura", "aseguran", "aseguró",
  "aseguraron", "afirma", "afirman", "afirmó", "afirmaron", "anuncia",
  "anuncian", "anunció", "anunciaron", "pide", "piden", "pidió",
  "pidieron", "advierte", "advierten", "advirtió", "advirtieron",
  "explica", "explican", "explicó", "explicaron", "señala", "señalan",
  "señaló", "señalaron", "denuncia", "denuncian", "denunció",
  "denunciaron", "acusa", "acusan", "acusó", "acusaron", "critica",
  "critican", "criticó", "criticaron", "defiende", "defienden",
  "defendió", "defendieron", "confirma", "confirman", "confirmó",
  "confirmaron", "revela", "revelan", "reveló", "revelaron", "indica",
  "indican", "indicó", "indicaron", "apunta", "apuntan", "apuntó",
  "apuntaron", "sostiene", "sostienen", "sostuvo", "sostuvieron",
  "considera", "consideran", "consideró", "consideraron", "cree",
  "creen", "creyó", "creyeron", "opina", "opinan", "opinó", "opinaron",
  "informa", "informan", "informó", "informaron", "publica", "publican",
  "publicó", "publicaron", "responde", "responden", "respondió",
  "respondieron", "pregunta", "preguntan", "preguntó", "preguntaron",
  "recuerda", "recuerdan", "recordó", "recordaron",
  // Tiempo
  "hoy", "ayer", "mañana", "anteayer", "pasado", "próximo", "lunes",
  "martes", "miércoles", "jueves", "viernes", "sábado", "domingo",
  "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
  "agosto", "septiembre", "setiembre", "octubre", "noviembre",
  "diciembre", "año", "años", "día", "días", "hora", "horas", "minuto",
  "minutos", "semana", "semanas", "mes", "meses", "siglo", "siglos",
  "madrugada", "mediodía", "noche", "momento", "instante", "rato",
  "fecha",
  // Relleno periodístico
  "última", "último", "últimas", "últimos", "directo", "vídeo", "video",
  "foto", "fotos", "claves", "clave", "noticia", "noticias", "caso",
  "polémica", "debate", "explicación", "resumen", "datos", "dato",
  "nueva", "nuevo", "nuevas", "nuevos", "gran", "grande", "grandes",
  "parte", "partes", "fin", "vez", "veces", "cosa", "cosas",
  "primer", "primera", "primero", "primeros", "primeras", "final",
  // Unidades y numerales sueltos escritos con letra
  "millón", "millones", "euro", "euros", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho",
  "nueve", "diez", "once", "doce", "trece", "catorce", "quince",
  "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte",
  "veintiuno", "veintiún", "veintidós", "veintitrés", "veinticuatro",
  "veinticinco", "veintiséis", "veintisiete", "veintiocho",
  "veintinueve", "treinta", "cuarenta", "cincuenta", "sesenta",
  "setenta", "ochenta", "noventa", "cien", "ciento", "mil",
];

const ACCENTS = {
  á: "a", à: "a", ä: "a", â: "a", ã: "a", å: "a",
  é: "e", è: "e", ë: "e", ê: "e", ē: "e",
  í: "i", ì: "i", ï: "i", î: "i", ī: "i",
  ó: "o", ò: "o", ö: "o", ô: "o", õ: "o",
  ú: "u", ù: "u", ü: "u", û: "u", ū: "u",
  ç: "c",
};

function stripAccents(text) {
  let result = "";
  for (const char of String(text ?? "").toLowerCase()) {
    if (char === "ñ") {
      result += "ñ";
      continue;
    }
    const decomposed = char.normalize("NFD");
    result += ACCENTS[char] ?? decomposed[0] ?? "";
  }
  return result;
}

/** Letras iniciales que delatan la misma familia («sentir» y «sentido»). */
const FAMILY_LENGTH = 5;

function familyKey(key) {
  return key.slice(0, FAMILY_LENGTH);
}

/** Clave de comparación: minúsculas, sin tildes, ñ conservada y plural simple. */
function foldKey(raw) {
  const text = stripAccents(raw);
  if (!/[\p{L}]/u.test(text)) return text;
  if (
    text.length > 4 &&
    text.endsWith("s") &&
    !/(?:is|us|ss)$/.test(text)
  ) {
    return text.slice(0, -1);
  }
  return text;
}

const STOPWORD_KEYS = new Set(STOPWORDS.map(foldKey));

const NUMBER_UNIT_BLOCK = new Set(
  [
    "a", "al", "con", "de", "del", "el", "en", "entre", "e",
    "la", "las", "lo", "los", "o", "para", "por", "que", "se",
    "sin", "sobre", "su", "sus", "tras", "u", "un", "una", "unas",
    "unos", "y",
  ].map(foldKey),
);

const TOKEN_RE = /\d+(?:[.,-]\d+)*(?:%)?|[\p{L}\p{M}]+|[^\s\p{L}\p{M}\d]/gu;

function tokenize(title) {
  const tokens = [];
  let clause = 0;
  let position = 0;
  // «10.800€» cuenta igual que «10.800 euros».
  const text = String(title ?? "").replace(/(\d)\s*€/g, "$1 euros");
  for (const match of text.matchAll(TOKEN_RE)) {
    const raw = match[0];
    if (/^\d/.test(raw)) {
      tokens.push({ raw, key: foldKey(raw), type: "number", clause, position });
      position += 1;
    } else if (/[\p{L}\p{M}]/u.test(raw)) {
      tokens.push({ raw, key: foldKey(raw), type: "word", clause, position });
      position += 1;
    } else {
      clause += 1;
      position = 0;
    }
  }
  return tokens;
}

function markContent(tokens) {
  const content = new Array(tokens.length).fill(false);
  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index];
    if (token.type === "word") {
      content[index] = !STOPWORD_KEYS.has(token.key);
    }
  }
  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index];
    if (token.type !== "number") continue;
    if (token.raw.endsWith("%")) {
      content[index] = true;
      continue;
    }
    const next = tokens[index + 1];
    if (
      next &&
      next.clause === token.clause &&
      next.type === "word" &&
      !NUMBER_UNIT_BLOCK.has(next.key)
    ) {
      content[index] = true;
      content[index + 1] = true;
    }
  }
  return content;
}

function candidateOccurrences(tokens) {
  const content = markContent(tokens);
  const clauses = new Map();
  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index];
    if (!clauses.has(token.clause)) clauses.set(token.clause, []);
    clauses.get(token.clause).push({ token, content: content[index] });
  }

  const occurrences = [];

  for (const clauseTokens of clauses.values()) {
    const emit = (start, end) => {
      const slice = clauseTokens.slice(start, end + 1);
      // Ni el número sin su unidad («21.300») ni la unidad sin su número («millones»).
      const last = slice[slice.length - 1].token;
      if (last.type === "number" && !last.raw.endsWith("%")) return;
      const first = slice[0].token;
      if (STOPWORD_KEYS.has(first.key) && !["no", "sin"].includes(first.key)) return;
      const tokenKeys = slice.map((entry) => entry.token.key);
      const contentKeys = new Set();
      let contentCount = 0;
      for (let i = 0; i < slice.length; i += 1) {
        const entry = slice[i];
        const key = entry.token.key;
        const leadingNoSin =
          i === 0 &&
          (key === foldKey("no") || key === foldKey("sin")) &&
          slice[i + 1]?.content;
        if (entry.content || leadingNoSin) {
          contentKeys.add(key);
          contentCount += 1;
        }
      }
      occurrences.push({
        key: tokenKeys.join(" "),
        tokenKeys,
        contentKeys,
        contentCount,
      });
    };

    const extend = (startIndex, endIndex, count) => {
      let last = endIndex;
      let words = count;
      while (last + 1 < clauseTokens.length && words < 3) {
        const next = clauseTokens[last + 1];
        if (next.content) {
          last += 1;
          words += 1;
          emit(startIndex, last);
          continue;
        }
        const key = next.token.key;
        const deKey = foldKey("de");
        const delKey = foldKey("del");
        const laKey = foldKey("la");
        if (key === delKey) {
          const unit = clauseTokens[last + 2];
          if (!unit?.content) break;
          last += 2;
          words += 1;
          emit(startIndex, last);
          continue;
        }
        if (key === deKey) {
          const maybeLa = clauseTokens[last + 2];
          const unit = clauseTokens[last + 3];
          if (maybeLa?.token.key === laKey && unit?.content) {
            last += 3;
            words += 1;
            emit(startIndex, last);
            continue;
          }
          const directUnit = clauseTokens[last + 2];
          if (directUnit?.content) {
            last += 2;
            words += 1;
            emit(startIndex, last);
            continue;
          }
        }
        break;
      }
    };

    for (let index = 0; index < clauseTokens.length; index += 1) {
      const entry = clauseTokens[index];
      const key = entry.token.key;
      if (entry.content) {
        emit(index, index);
        extend(index, index, 1);
        continue;
      }
      const noSin =
        key === foldKey("no") || key === foldKey("sin");
      const next = clauseTokens[index + 1];
      if (noSin && next?.content) {
        emit(index, index + 1);
        extend(index, index + 1, 2);
      }
    }
  }

  return occurrences;
}

function collectStats(tokensByHeadline) {
  const stats = new Map();
  let order = 0;
  for (const tokens of tokensByHeadline) {
    for (const token of tokens) {
      if (token.type !== "word" && token.type !== "number") continue;
      let entry = stats.get(token.key);
      if (!entry) {
        entry = { forms: new Map(), total: 0, upperMid: 0 };
        stats.set(token.key, entry);
      }
      entry.total += 1;
      let form = entry.forms.get(token.raw);
      if (!form) {
        form = { count: 0, first: order };
        entry.forms.set(token.raw, form);
      }
      form.count += 1;
      order += 1;
      if (
        token.type === "word" &&
        token.position > 0 &&
        token.raw !== token.raw.toLowerCase()
      ) {
        entry.upperMid += 1;
      }
    }
  }
  return stats;
}

function formLabel(tokenKey, stats) {
  const entry = stats.get(tokenKey);
  if (!entry) return tokenKey;
  let bestForm = tokenKey;
  let bestCount = -1;
  let bestFirst = Number.POSITIVE_INFINITY;
  for (const [form, info] of entry.forms) {
    if (
      info.count > bestCount ||
      (info.count === bestCount && info.first < bestFirst)
    ) {
      bestForm = form;
      bestCount = info.count;
      bestFirst = info.first;
    }
  }
  if (entry.upperMid * 2 > entry.total) return bestForm;
  return bestForm.toLowerCase();
}

function entityWordKeys(entities) {
  const keys = new Set();
  const list = Array.isArray(entities) ? entities : [entities];
  for (const entity of list) {
    if (entity == null) continue;
    for (const token of tokenize(String(entity))) {
      keys.add(token.key);
    }
  }
  return keys;
}

/**
 * Palabras compartidas por los titulares de varios medios:
 * [{ label, sources }] elegidas de forma voraz y ordenadas por medios.
 */
export function titleKeywords(headlines, entities = [], limit = 6) {
  const list = Array.isArray(headlines) ? headlines : [];
  if (list.length === 0 || !(limit > 0)) return [];

  const tokensByHeadline = list.map((headline) => tokenize(headline?.title ?? ""));
  const stats = collectStats(tokensByHeadline);
  const entityKeys = entityWordKeys(entities);
  const entityFamilies = new Set([...entityKeys].map(familyKey));
  // «Jenni» es la Jennifer de los nombres; «condena» no es un nombre propio.
  const isName = (key) =>
    entityKeys.has(key) ||
    (key.length >= FAMILY_LENGTH &&
      entityFamilies.has(familyKey(key)) &&
      formLabel(key, stats) !== formLabel(key, stats).toLowerCase());

  const candidates = new Map();
  let mediaCount = new Set();

  for (let index = 0; index < list.length; index += 1) {
    const source = String(list[index]?.source ?? "");
    mediaCount.add(source);
    const seenInHeadline = new Set();
    for (const occurrence of candidateOccurrences(tokensByHeadline[index])) {
      if (seenInHeadline.has(occurrence.key)) continue;
      seenInHeadline.add(occurrence.key);

      let candidate = candidates.get(occurrence.key);
      if (!candidate) {
        candidate = {
          key: occurrence.key,
          tokenKeys: occurrence.tokenKeys,
          contentKeys: occurrence.contentKeys,
          contentCount: occurrence.contentCount,
          sources: [],
          sourceSet: new Set(),
        };
        candidates.set(occurrence.key, candidate);
      }
      if (!candidate.sourceSet.has(source)) {
        candidate.sourceSet.add(source);
        candidate.sources.push(source);
      }
    }
  }

  mediaCount = mediaCount.size;

  const eligible = [];
  for (const candidate of candidates.values()) {
    if (candidate.sources.length < 2) continue;
    if (mediaCount >= 4 && candidate.sources.length === mediaCount) continue;
    let containsEntity = false;
    for (const key of candidate.contentKeys) {
      if (isName(key)) {
        containsEntity = true;
        break;
      }
    }
    if (containsEntity) continue;
    const label = candidate.tokenKeys
      .map((key) => formLabel(key, stats))
      .join(" ");
    const score =
      candidate.sources.length *
      (1 + 0.5 * (candidate.contentCount - 1));
    eligible.push({ ...candidate, label, score });
  }

  eligible.sort((left, right) => {
    if (right.score !== left.score) return right.score - left.score;
    if (right.sources.length !== left.sources.length) {
      return right.sources.length - left.sources.length;
    }
    return left.label.localeCompare(right.label, "es");
  });

  const chosen = [];
  const usedFamilies = new Set();
  for (const candidate of eligible) {
    if (chosen.length >= limit) break;
    let clash = false;
    for (const key of candidate.contentKeys) {
      if (usedFamilies.has(familyKey(key))) {
        clash = true;
        break;
      }
    }
    if (clash) continue;
    chosen.push(candidate);
    for (const key of candidate.contentKeys) usedFamilies.add(familyKey(key));
  }

  chosen.sort((left, right) => right.sources.length - left.sources.length);

  return chosen.map((candidate) => ({
    label: candidate.label,
    sources: [...candidate.sources],
  }));
}
