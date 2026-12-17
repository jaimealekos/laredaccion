/* Estadísticas de consumo de IA separadas por función. Funciones puras. */

function number(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function bucketMap(buckets) {
  const map = new Map();
  for (const bucket of asArray(buckets)) {
    if (!bucket || typeof bucket.key !== "string") continue;
    map.set(bucket.key, bucket);
  }
  return map;
}

/**
 * Consumo por función: hoy y mes en curso.
 *
 * `todayBuckets` y `monthBuckets` son listas `UsageBucket` de la API
 * (`by_kind_today` y `by_kind`). Devuelve una fila por función presente en
 * cualquiera de los dos periodos, ordenadas por gasto del mes.
 */
export function functionUsageSummary(todayBuckets, monthBuckets) {
  const today = bucketMap(todayBuckets);
  const month = bucketMap(monthBuckets);
  const keys = [...new Set([...today.keys(), ...month.keys()])];
  let totalUsd = 0;
  for (const bucket of month.values()) totalUsd += number(bucket.usd);

  const rows = keys.map((key) => {
    const t = today.get(key) ?? {};
    const m = month.get(key) ?? {};
    const prompt = number(m.prompt_tokens);
    const completion = number(m.completion_tokens);
    const usdMonth = number(m.usd);
    return {
      key,
      callsToday: number(t.calls),
      tokensToday: number(t.prompt_tokens) + number(t.completion_tokens),
      usdToday: number(t.usd),
      callsMonth: number(m.calls),
      promptTokensMonth: prompt,
      completionTokensMonth: completion,
      tokensMonth: prompt + completion,
      usdMonth,
      percentMonth: totalUsd > 0 ? (usdMonth / totalUsd) * 100 : 0,
    };
  });
  rows.sort((left, right) => right.usdMonth - left.usdMonth || left.key.localeCompare(right.key));

  return {
    rows,
    total: {
      callsToday: rows.reduce((sum, row) => sum + row.callsToday, 0),
      tokensToday: rows.reduce((sum, row) => sum + row.tokensToday, 0),
      usdToday: rows.reduce((sum, row) => sum + row.usdToday, 0),
      callsMonth: rows.reduce((sum, row) => sum + row.callsMonth, 0),
      promptTokensMonth: rows.reduce((sum, row) => sum + row.promptTokensMonth, 0),
      completionTokensMonth: rows.reduce((sum, row) => sum + row.completionTokensMonth, 0),
      tokensMonth: rows.reduce((sum, row) => sum + row.tokensMonth, 0),
      usdMonth: totalUsd,
      percentMonth: totalUsd > 0 ? 100 : 0,
    },
  };
}

/**
 * Consumo del mes desglosado por día y función.
 *
 * `monthKindsByDay` es `month_kinds_by_day` de la API. Devuelve una fila por
 * día con actividad y función, en el orden de los días recibidos; dentro de
 * cada día, las funciones van de mayor a menor gasto. `percentDay` es la parte
 * de esa función en el gasto total de su día.
 */
export function functionUsageByDay(monthKindsByDay) {
  const rows = [];
  const total = {
    calls: 0,
    promptTokens: 0,
    completionTokens: 0,
    tokens: 0,
    usd: 0,
  };

  for (const day of asArray(monthKindsByDay)) {
    const byKind = day?.by_kind && typeof day.by_kind === "object" ? day.by_kind : {};
    const entries = Object.entries(byKind);
    const dayUsd = entries.reduce((sum, [, bucket]) => sum + number(bucket?.usd), 0);
    const ordered = entries.sort(
      (left, right) =>
        number(right[1]?.usd) - number(left[1]?.usd) || left[0].localeCompare(right[0]),
    );
    for (const [key, bucket] of ordered) {
      const calls = number(bucket?.calls);
      const prompt = number(bucket?.prompt_tokens);
      const completion = number(bucket?.completion_tokens);
      const usd = number(bucket?.usd);
      if (calls === 0 && prompt === 0 && completion === 0 && usd === 0) continue;
      const tokens = prompt + completion;
      rows.push({
        day: String(day?.day ?? ""),
        key,
        calls,
        promptTokens: prompt,
        completionTokens: completion,
        tokens,
        usd,
        percentDay: dayUsd > 0 ? (usd / dayUsd) * 100 : 0,
      });
      total.calls += calls;
      total.promptTokens += prompt;
      total.completionTokens += completion;
      total.tokens += tokens;
      total.usd += usd;
    }
  }

  return { rows, total };
}
