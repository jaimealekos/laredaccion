import test from "node:test";
import assert from "node:assert/strict";

import { functionUsageByDay, functionUsageSummary } from "../js/usage.js";

test("functionUsageSummary separa hoy y mes por función y calcula porcentajes", () => {
  const today = [
    {
      key: "redaccion",
      calls: 2,
      prompt_tokens: 100,
      completion_tokens: 40,
      usd: 0.2,
    },
    { key: "tag", calls: 1, prompt_tokens: 10, completion_tokens: 5, usd: 0.05 },
  ];
  const month = [
    {
      key: "tag",
      calls: 10,
      prompt_tokens: 100,
      completion_tokens: 50,
      usd: 0.75,
    },
    {
      key: "redaccion",
      calls: 3,
      prompt_tokens: 200,
      completion_tokens: 80,
      usd: 0.25,
    },
  ];

  const result = functionUsageSummary(today, month);

  assert.deepEqual(
    result.rows.map((row) => row.key),
    ["tag", "redaccion"],
  );
  const tag = result.rows[0];
  assert.equal(tag.callsToday, 1);
  assert.equal(tag.tokensToday, 15);
  assert.equal(tag.usdToday, 0.05);
  assert.equal(tag.callsMonth, 10);
  assert.equal(tag.promptTokensMonth, 100);
  assert.equal(tag.completionTokensMonth, 50);
  assert.equal(tag.tokensMonth, 150);
  assert.equal(tag.usdMonth, 0.75);
  assert.equal(tag.percentMonth, 75);
  assert.equal(result.rows[1].percentMonth, 25);
  assert.deepEqual(result.total, {
    callsToday: 3,
    tokensToday: 155,
    usdToday: 0.25,
    callsMonth: 13,
    promptTokensMonth: 300,
    completionTokensMonth: 130,
    tokensMonth: 430,
    usdMonth: 1,
    percentMonth: 100,
  });
  assert.deepEqual(functionUsageSummary(null, null), {
    rows: [],
    total: {
      callsToday: 0,
      tokensToday: 0,
      usdToday: 0,
      callsMonth: 0,
      promptTokensMonth: 0,
      completionTokensMonth: 0,
      tokensMonth: 0,
      usdMonth: 0,
      percentMonth: 0,
    },
  });
});

test("functionUsageByDay desglosa cada día y función con porcentaje del día", () => {
  const month = [
    { day: "2026-12-01", by_kind: {} },
    {
      day: "2026-12-02",
      by_kind: {
        tag: { calls: 2, prompt_tokens: 20, completion_tokens: 10, usd: 0.3 },
        merge: { calls: 1, prompt_tokens: 30, completion_tokens: 0, usd: 0.7 },
      },
    },
    {
      day: "2026-12-03",
      by_kind: {
        redaccion: { calls: 1, prompt_tokens: 80, completion_tokens: 20, usd: 0.2 },
      },
    },
  ];

  const result = functionUsageByDay(month);

  assert.deepEqual(
    result.rows.map((row) => [row.day, row.key, row.percentDay]),
    [
      ["2026-12-02", "merge", 70],
      ["2026-12-02", "tag", 30],
      ["2026-12-03", "redaccion", 100],
    ],
  );
  assert.equal(result.rows[0].tokens, 30);
  assert.equal(result.rows[1].calls, 2);
  assert.deepEqual(result.total, {
    calls: 4,
    promptTokens: 130,
    completionTokens: 30,
    tokens: 160,
    usd: 1.2,
  });
  assert.deepEqual(functionUsageByDay(null), {
    rows: [],
    total: { calls: 0, promptTokens: 0, completionTokens: 0, tokens: 0, usd: 0 },
  });
});
