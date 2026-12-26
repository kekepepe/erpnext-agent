'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const ROOT = path.resolve(__dirname, '..');
const TIMELINE_MODULE_URL = pathToFileURL(
  path.join(ROOT, 'agent_web/src/components/agent/timelineModel.ts'),
).href;
const ZH_LABELS_MODULE_URL = pathToFileURL(
  path.join(ROOT, 'agent_web/src/utils/zhLabels.ts'),
).href;

let timelineModPromise = null;
function loadTimelineModel() {
  if (!timelineModPromise) {
    timelineModPromise = import(TIMELINE_MODULE_URL);
  }
  return timelineModPromise;
}

let zhLabelsModPromise = null;
function loadZhLabels() {
  if (!zhLabelsModPromise) {
    zhLabelsModPromise = import(ZH_LABELS_MODULE_URL);
  }
  return zhLabelsModPromise;
}

test('PRD 6.4 固定时钟示例：5 次工具调用并集 4.2 秒、模型响应 2.5 秒、实际处理 7.0 秒、含人工等待 12 秒总计 19.0 秒', async () => {
  const { reduceAgentRunEvents, buildTimingDisplay, formatSeconds } = await loadTimelineModel();
  const T0 = 1_700_000_000_000;

  // Timeline matching PRD 6.4 example:
  // Model 1: [0, 1000] (1.0s)
  // Tool 1 查欠货: [1000, 2200] (1.2s)
  // Parallel group (查发货批次 0.9s + 查分仓库存 1.8s): [2200, 3100] & [2200, 4000] -> union 1.8s
  // Model 2: [4000, 4800] (0.8s)
  // Tool 4 核对缺口: [4800, 5200] (0.4s)
  // Tool 5 导出文件: [5200, 6000] (0.8s)
  // Wait for human: [6000, 18000] (12.0s)
  // Model 3: [18000, 18700] (0.7s) -> total model = 1.0 + 0.8 + 0.7 = 2.5s
  // Other processing: [18700, 19000] (0.3s)
  // Total = 19.0s, Active = 7.0s, Tool union = 1.2 + 1.8 + 0.4 + 0.8 = 4.2s
  const events = [
    { runId: 'run-64', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
    { runId: 'run-64', seq: 2, timestamp: '', timestampMs: T0, type: 'model_started', callId: 'm1', payload: {} },
    { runId: 'run-64', seq: 3, timestamp: '', timestampMs: T0 + 1000, type: 'model_finished', callId: 'm1', durationMs: 1000, payload: { thinkingAvailable: false } },
    { runId: 'run-64', seq: 4, timestamp: '', timestampMs: T0 + 1000, type: 'summary', payload: { text: '按原单行核对已发量，再按商品汇总，避免重复分配库存。' } },
    { runId: 'run-64', seq: 5, timestamp: '', timestampMs: T0 + 1000, type: 'tool_started', callId: 'c1', payload: { toolId: 'get_backorders', zhName: '查欠货', target: '客户 A' } },
    { runId: 'run-64', seq: 6, timestamp: '', timestampMs: T0 + 2200, type: 'tool_finished', callId: 'c1', durationMs: 1200, payload: { status: 'success', summary: '找到 12 行' } },
    { runId: 'run-64', seq: 7, timestamp: '', timestampMs: T0 + 2200, type: 'tool_started', callId: 'c2', parallelGroupId: 'pg1', payload: { toolId: 'get_shipments', zhName: '查发货批次' } },
    { runId: 'run-64', seq: 8, timestamp: '', timestampMs: T0 + 2200, type: 'tool_started', callId: 'c3', parallelGroupId: 'pg1', payload: { toolId: 'get_stock', zhName: '查分仓库存', target: '一号仓' } },
    { runId: 'run-64', seq: 9, timestamp: '', timestampMs: T0 + 3100, type: 'tool_finished', callId: 'c2', parallelGroupId: 'pg1', durationMs: 900, payload: { status: 'success', summary: '关联 3 个批次' } },
    { runId: 'run-64', seq: 10, timestamp: '', timestampMs: T0 + 4000, type: 'tool_finished', callId: 'c3', parallelGroupId: 'pg1', durationMs: 1800, payload: { status: 'success', summary: '一号仓 · 8 个商品' } },
    { runId: 'run-64', seq: 11, timestamp: '', timestampMs: T0 + 4000, type: 'model_started', callId: 'm2', payload: {} },
    { runId: 'run-64', seq: 12, timestamp: '', timestampMs: T0 + 4800, type: 'model_finished', callId: 'm2', durationMs: 800, payload: { thinkingAvailable: false } },
    { runId: 'run-64', seq: 13, timestamp: '', timestampMs: T0 + 4800, type: 'tool_started', callId: 'c4', payload: { toolId: 'calculate_shortage', zhName: '核对缺口' } },
    { runId: 'run-64', seq: 14, timestamp: '', timestampMs: T0 + 5200, type: 'tool_finished', callId: 'c4', durationMs: 400, payload: { status: 'success', summary: '3 个商品仍有缺口' } },
    { runId: 'run-64', seq: 15, timestamp: '', timestampMs: T0 + 5200, type: 'tool_started', callId: 'c5', payload: { toolId: 'export_file', zhName: '导出文件' } },
    { runId: 'run-64', seq: 16, timestamp: '', timestampMs: T0 + 6000, type: 'tool_finished', callId: 'c5', durationMs: 800, payload: { status: 'success', summary: '缺口明细.xlsx' } },
    { runId: 'run-64', seq: 17, timestamp: '', timestampMs: T0 + 6000, type: 'awaiting_clarification', payload: { prompt: '请确认仓库口径', items: [] } },
    { runId: 'run-64', seq: 18, timestamp: '', timestampMs: T0 + 18000, type: 'resumed', payload: {} },
    { runId: 'run-64', seq: 19, timestamp: '', timestampMs: T0 + 18000, type: 'model_started', callId: 'm3', payload: {} },
    { runId: 'run-64', seq: 20, timestamp: '', timestampMs: T0 + 18700, type: 'model_finished', callId: 'm3', durationMs: 700, payload: { thinkingAvailable: false } },
    { runId: 'run-64', seq: 21, timestamp: '', timestampMs: T0 + 19000, type: 'run_completed', payload: { finalReply: '8 个商品中有 5 个可补齐，其余 3 个仍有缺口。尚未发货或扣库。' } },
  ];

  const reduced = reduceAgentRunEvents(events);
  assert.equal(reduced.status, 'completed');
  assert.equal(reduced.timing.toolCallCount, 5);
  assert.equal(reduced.timing.toolActiveMs, 4200);
  assert.equal(reduced.timing.modelResponseMs, 2500);
  assert.equal(reduced.timing.waitMs, 12000);
  assert.equal(reduced.timing.totalMs, 19000);
  assert.equal(reduced.timing.activeProcessingMs, 7000);
  assert.equal(reduced.timing.otherProcessingMs, 300);
  assert.equal(reduced.defaultCollapsed, true);

  // Verify parallel grouping structure: single(c1), parallel_group(c2,c3), single(c4), single(c5)
  assert.equal(reduced.groupedTools.length, 4);
  assert.equal(reduced.groupedTools[0].kind, 'single');
  assert.equal(reduced.groupedTools[1].kind, 'parallel_group');
  assert.equal(reduced.groupedTools[1].items.length, 2);
  assert.equal(reduced.groupedTools[2].kind, 'single');
  assert.equal(reduced.groupedTools[3].kind, 'single');

  const display = buildTimingDisplay(reduced, { nowMs: T0 + 99_999 });
  assert.equal(display.isFrozen, true);
  assert.equal(formatSeconds(reduced.timing.toolActiveMs), '4.2 秒');
  assert.equal(display.totalElapsedLabel, '19.0 秒');
  assert.equal(display.activeProcessingLabel, '7.0 秒');
  assert.equal(display.waitLabel, '等待人工 12.0 秒');
  assert.equal(display.thinkingLabel, null);
  assert.equal(display.modelResponseLabel, '模型响应 2.5 秒');
  assert.match(display.headline, /总计 19\.0 秒/);
  assert.match(display.headline, /实际处理 7\.0 秒/);
  assert.match(display.headline, /5 次工具调用/);
  assert.doesNotMatch(display.headline, /思考/);
});

test('PRD 6.6 三种模型计时模式：仅可信推理时长才展示已思考，后两种绝不虚构思考时间', async () => {
  const { reduceAgentRunEvents, buildTimingDisplay } = await loadTimelineModel();
  const T0 = 1_700_000_010_000;

  // Mode 1: Explicit independent thinking duration
  const withThinking = reduceAgentRunEvents([
    { runId: 'r-think', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
    { runId: 'r-think', seq: 2, timestamp: '', timestampMs: T0, type: 'model_started', callId: 'm1', payload: {} },
    {
      runId: 'r-think',
      seq: 3,
      timestamp: '',
      timestampMs: T0 + 2500,
      type: 'model_finished',
      callId: 'm1',
      durationMs: 2500,
      payload: { thinkingAvailable: true, thinkingMs: 1400 },
    },
    { runId: 'r-think', seq: 4, timestamp: '', timestampMs: T0 + 2600, type: 'run_completed', payload: { finalReply: '完成' } },
  ]);
  const d1 = buildTimingDisplay(withThinking);
  assert.equal(d1.thinkingLabel, '已思考 1.4 秒');
  assert.equal(d1.modelResponseLabel, '模型响应 2.5 秒');
  assert.match(d1.headline, /已思考 1\.4 秒/);

  // Mode 2: Model latency only (no independent thinking timer)
  const latencyOnly = reduceAgentRunEvents([
    { runId: 'r-lat', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
    { runId: 'r-lat', seq: 2, timestamp: '', timestampMs: T0, type: 'model_started', callId: 'm1', payload: {} },
    {
      runId: 'r-lat',
      seq: 3,
      timestamp: '',
      timestampMs: T0 + 2500,
      type: 'model_finished',
      callId: 'm1',
      durationMs: 2500,
      payload: { thinkingAvailable: false },
    },
    { runId: 'r-lat', seq: 4, timestamp: '', timestampMs: T0 + 2600, type: 'run_completed', payload: { finalReply: '完成' } },
  ]);
  const d2 = buildTimingDisplay(latencyOnly);
  assert.equal(d2.thinkingLabel, null);
  assert.equal(d2.modelResponseLabel, '模型响应 2.5 秒');
  assert.doesNotMatch(d2.headline, /思考/);

  // Mode 3: Deterministic (no model)
  const deterministic = reduceAgentRunEvents([
    { runId: 'r-det', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'deterministic' } },
    { runId: 'r-det', seq: 2, timestamp: '', timestampMs: T0 + 50, type: 'tool_started', callId: 'c1', payload: { toolId: 'resolve_price', zhName: '按条件取价' } },
    { runId: 'r-det', seq: 3, timestamp: '', timestampMs: T0 + 450, type: 'tool_finished', callId: 'c1', durationMs: 400, payload: { status: 'success', summary: '单价 ¥3.50' } },
    { runId: 'r-det', seq: 4, timestamp: '', timestampMs: T0 + 500, type: 'run_completed', payload: { finalReply: '已核对价格。' } },
  ]);
  const d3 = buildTimingDisplay(deterministic);
  assert.equal(d3.thinkingLabel, null);
  assert.equal(d3.modelResponseLabel, null);
  assert.match(d3.modeLabel, /确定性/);
  assert.match(d3.headline, /确定性处理/);
  assert.doesNotMatch(d3.headline, /思考/);

  // Disconnected or waiting freezes timer so finished/active clocks never keep growing
  const waitingState = reduceAgentRunEvents([
    { runId: 'r-wait', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'deterministic' } },
    { runId: 'r-wait', seq: 2, timestamp: '', timestampMs: T0 + 1500, type: 'awaiting_clarification', payload: { prompt: '选规格', items: [] } },
  ]);
  const dWait = buildTimingDisplay(waitingState, { nowMs: T0 + 60_000 });
  assert.equal(dWait.isFrozen, true);
  assert.equal(dWait.activeProcessingLabel, '0.0 秒');

  const disconnectedRunning = reduceAgentRunEvents([
    { runId: 'r-disc', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
  ], { baseTiming: { acceptedAtMs: T0, totalMs: 2000, activeProcessingMs: 2000 } });
  const dDisc = buildTimingDisplay(disconnectedRunning, { nowMs: T0 + 50_000, disconnected: true });
  assert.equal(dDisc.isFrozen, true);
  assert.equal(dDisc.activeProcessingLabel, '2.0 秒');
});

test('PRD 6.6 去重、并行乱序归并、重试留痕与停止态（已完成/已取消/待核实）', async () => {
  const { reduceAgentRunEvents } = await loadTimelineModel();
  const T0 = 1_700_000_020_000;

  // Duplicate seq=3 and out-of-order c2 finished BEFORE c2 started, plus retry on c1, plus stop with in-flight write & read
  const events = [
    { runId: 'r-ooo', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
    { runId: 'r-ooo', seq: 2, timestamp: '', timestampMs: T0 + 100, type: 'tool_started', callId: 'c1', attempt: 1, payload: { toolId: 'get_stock', zhName: '查分仓库存' } },
    { runId: 'r-ooo', seq: 3, timestamp: '', timestampMs: T0 + 400, type: 'tool_finished', callId: 'c1', attempt: 1, durationMs: 300, payload: { status: 'unavailable', summary: '接口超时' } },
    // Duplicate seq=3 should be ignored!
    { runId: 'r-ooo', seq: 3, timestamp: '', timestampMs: T0 + 400, type: 'tool_finished', callId: 'c1', attempt: 1, durationMs: 300, payload: { status: 'unavailable', summary: '重复事件' } },
    // Retry attempt 2 of c1 succeeds
    { runId: 'r-ooo', seq: 4, timestamp: '', timestampMs: T0 + 500, type: 'tool_started', callId: 'c1', attempt: 2, payload: { toolId: 'get_stock', zhName: '查分仓库存' } },
    { runId: 'r-ooo', seq: 5, timestamp: '', timestampMs: T0 + 900, type: 'tool_finished', callId: 'c1', attempt: 2, durationMs: 400, payload: { status: 'success', summary: '库存 120 件' } },
    // Out-of-order: c2 tool_finished arrives at seq=6 before c2 tool_started at seq=7
    { runId: 'r-ooo', seq: 6, timestamp: '', timestampMs: T0 + 1200, type: 'tool_finished', callId: 'c2', durationMs: 200, payload: { toolId: 'resolve_price', zhName: '按条件取价', status: 'success', summary: '单价 ¥3.50' } },
    { runId: 'r-ooo', seq: 7, timestamp: '', timestampMs: T0 + 1000, type: 'tool_started', callId: 'c2', payload: { toolId: 'resolve_price', zhName: '按条件取价', params: { sku: 'HW-M8-30' } } },
    // Two in-flight calls when stopped: c3 read-only, c4 write
    { runId: 'r-ooo', seq: 8, timestamp: '', timestampMs: T0 + 1300, type: 'tool_started', callId: 'c3', payload: { toolId: 'search_knowledge', zhName: '搜索业务资料', isWrite: false } },
    { runId: 'r-ooo', seq: 9, timestamp: '', timestampMs: T0 + 1350, type: 'tool_started', callId: 'c4', payload: { toolId: 'create_draft', zhName: '新建业务草稿', riskLevel: 'L3' } },
    {
      runId: 'r-ooo',
      seq: 10,
      timestamp: '',
      timestampMs: T0 + 1600,
      type: 'run_stopped',
      payload: {
        completedCalls: [{ callId: 'c1', zhName: '查分仓库存' }, { callId: 'c2', zhName: '按条件取价' }],
        cancelledCalls: [{ callId: 'c3', zhName: '搜索业务资料', reason: '用户点击停止' }],
        pendingVerification: [{ callId: 'c4', zhName: '新建业务草稿', reason: '已发出写请求，需回读核实' }],
      },
    },
  ];

  const reduced = reduceAgentRunEvents(events);
  assert.equal(reduced.status, 'stopped');
  assert.equal(reduced.defaultCollapsed, false, '停止态必须默认保持展开');
  assert.equal(reduced.events.length, 10, '重复 seq=3 必须去重');
  assert.equal(reduced.toolCalls.length, 4, '每个 callId 仅应出现一条记录');

  const c1 = reduced.toolCalls.find((t) => t.callId === 'c1');
  assert.equal(c1.status, 'success');
  assert.equal(c1.attempt, 2);
  assert.equal(c1.previousAttempts.length, 1);
  assert.equal(c1.previousAttempts[0].status, 'unavailable');

  const c2 = reduced.toolCalls.find((t) => t.callId === 'c2');
  assert.equal(c2.status, 'success', '乱序到达的 tool_started 绝不能把已完成状态回退为 running');
  assert.deepEqual(c2.params, { sku: 'HW-M8-30' });

  const c3 = reduced.toolCalls.find((t) => t.callId === 'c3');
  const c4 = reduced.toolCalls.find((t) => t.callId === 'c4');
  assert.equal(c3.status, 'cancelled');
  assert.equal(c4.status, 'pending_verification');
  assert.equal(reduced.stopSummary.completedCalls.length, 2);
  assert.equal(reduced.stopSummary.cancelledCalls.length, 1);
  assert.equal(reduced.stopSummary.pendingVerification.length, 1);
});

test('纯中文状态与工具标签校验：无英文内部状态码裸露', async () => {
  const { formatRunStatusZh, formatToolStatusZh } = await loadTimelineModel();
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;

  const runStatuses = [
    'queued',
    'running',
    'awaiting_clarification',
    'awaiting_confirmation',
    'completed',
    'partial',
    'failed',
    'stopped',
  ];
  for (const s of runStatuses) {
    const zh = formatRunStatusZh(s);
    assert.ok(zh.length > 0, `run status ${s} must map to non-empty zh label`);
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `run status ${s} leaked English: ${zh}`);
  }

  const toolStatuses = [
    'planned',
    'running',
    'success',
    'empty',
    'clarification',
    'partial',
    'denied',
    'unavailable',
    'conflict',
    'pending_verification',
    'cancelled',
    'failed',
  ];
  for (const s of toolStatuses) {
    const zh = formatToolStatusZh(s);
    assert.ok(zh.length > 0, `tool status ${s} must map to non-empty zh label`);
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `tool status ${s} leaked English: ${zh}`);
  }
});

test('Batch B · PRD 6.4 五步调用链：并行分组含 2 项且 workingResult 与 exports 准确归并', async () => {
  const { reduceAgentRunEvents } = await loadTimelineModel();
  const T0 = 1_700_000_030_000;

  const workingResult = {
    resultRef: 'res_shortage_01',
    kind: 'shortage',
    title: '客户 A 一号仓缺口核对明细',
    source: 'merged',
    sourceLabel: 'ERP 实站库存 + 助手欠货台账',
    coverage: '客户 A 全部开放欠货 · 一号仓',
    asOf: '2026-12-22 20:15:00',
    complete: true,
    columns: [
      { key: 'sku', label: '商品编码', kind: 'text' },
      { key: 'availableQty', label: '一号仓可用', kind: 'number', align: 'right' },
      { key: 'shortageQty', label: '缺口数量', kind: 'number', align: 'right' },
    ],
    rows: [
      { sku: 'HW-M8-30', availableQty: 40, shortageQty: 15 },
      { sku: 'HW-WR-14', availableQty: 50, shortageQty: 0 },
    ],
    summary: { canFulfillCount: 5, shortageCount: 3 },
  };
  const exportArtifact = {
    exportId: 'exp_shortage_01',
    filename: '缺口明细.xlsx',
    format: 'xlsx',
    downloadUrl: '/api/v2/agent/exports/exp_shortage_01',
    rowCount: 3,
    coverage: '缺口 > 0 商品',
    source: 'merged',
  };

  const events = [
    { runId: 'r-b1', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
    { runId: 'r-b1', seq: 2, timestamp: '', timestampMs: T0 + 100, type: 'tool_started', callId: 't1', payload: { toolId: 'get_backorders' } },
    { runId: 'r-b1', seq: 3, timestamp: '', timestampMs: T0 + 1300, type: 'tool_finished', callId: 't1', durationMs: 1200, payload: { toolId: 'get_backorders', status: 'success', summary: '找到 12 行' } },
    { runId: 'r-b1', seq: 4, timestamp: '', timestampMs: T0 + 1300, type: 'tool_started', callId: 't2', parallelGroupId: 'pg-b1', payload: { toolId: 'get_shipments' } },
    { runId: 'r-b1', seq: 5, timestamp: '', timestampMs: T0 + 1300, type: 'tool_started', callId: 't3', parallelGroupId: 'pg-b1', payload: { toolId: 'get_stock' } },
    { runId: 'r-b1', seq: 6, timestamp: '', timestampMs: T0 + 2200, type: 'tool_finished', callId: 't2', parallelGroupId: 'pg-b1', durationMs: 900, payload: { toolId: 'get_shipments', status: 'success', summary: '关联 3 个批次' } },
    { runId: 'r-b1', seq: 7, timestamp: '', timestampMs: T0 + 3100, type: 'tool_finished', callId: 't3', parallelGroupId: 'pg-b1', durationMs: 1800, payload: { toolId: 'get_stock', status: 'success', summary: '一号仓 8 个商品' } },
    { runId: 'r-b1', seq: 8, timestamp: '', timestampMs: T0 + 3100, type: 'tool_started', callId: 't4', payload: { toolId: 'calculate_shortage' } },
    { runId: 'r-b1', seq: 9, timestamp: '', timestampMs: T0 + 3500, type: 'tool_finished', callId: 't4', durationMs: 400, payload: { toolId: 'calculate_shortage', status: 'success', summary: '3 个商品仍有缺口', workingResult } },
    { runId: 'r-b1', seq: 10, timestamp: '', timestampMs: T0 + 3500, type: 'tool_started', callId: 't5', payload: { toolId: 'export_file' } },
    { runId: 'r-b1', seq: 11, timestamp: '', timestampMs: T0 + 4300, type: 'tool_finished', callId: 't5', durationMs: 800, payload: { toolId: 'export_file', status: 'success', summary: '缺口明细.xlsx', exportArtifact } },
    { runId: 'r-b1', seq: 12, timestamp: '', timestampMs: T0 + 4500, type: 'run_completed', payload: { finalReply: '核对完成，已导出缺口明细。' } },
  ];

  const reduced = reduceAgentRunEvents(events);
  assert.equal(reduced.status, 'completed');
  assert.equal(reduced.groupedTools.length, 4);
  assert.equal(reduced.groupedTools[0].kind, 'single');
  assert.equal(reduced.groupedTools[0].item.zhName, '查欠货');
  assert.equal(reduced.groupedTools[1].kind, 'parallel_group');
  assert.equal(reduced.groupedTools[1].items.length, 2);
  assert.deepEqual(
    reduced.groupedTools[1].items.map((x) => x.zhName),
    ['查发货批次', '查分仓库存'],
  );
  assert.equal(reduced.groupedTools[2].item.zhName, '核对缺口');
  assert.equal(reduced.groupedTools[3].item.zhName, '导出文件');
  assert.equal(reduced.workingResult.resultRef, 'res_shortage_01');
  assert.equal(reduced.workingResult.rows.length, 2);
  assert.equal(reduced.exports.length, 1);
  assert.equal(reduced.exports[0].exportId, 'exp_shortage_01');
  assert.equal(reduced.exports[0].downloadUrl, '/api/v2/agent/exports/exp_shortage_01');
});

test('Batch B · 库存 unavailable 触发 run_partial：默认保持展开并保留已查欠货结果与警告', async () => {
  const { reduceAgentRunEvents } = await loadTimelineModel();
  const T0 = 1_700_000_040_000;

  const partialResult = {
    resultRef: 'res_backorders_only',
    kind: 'backorders',
    title: '客户 A 未发明细（库存接口不可用，未计算缺口）',
    source: 'assistant_ledger',
    coverage: '客户 A 全部未发欠货',
    complete: false,
    warnings: ['实时分仓库存接口当前不可用，已交付未发明细，库存字段保持未知（未按 0 替代）。'],
    columns: [
      { key: 'salesOrderId', label: '销售订单', kind: 'doc_link' },
      { key: 'backorderQty', label: '欠货量', kind: 'number', align: 'right' },
      { key: 'availableQty', label: '可用库存', kind: 'number', align: 'right' },
    ],
    rows: [{ salesOrderId: 'SAL-ORD-20261203-0001', backorderQty: 65, availableQty: null }],
  };

  const events = [
    { runId: 'r-b-part', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'deterministic' } },
    { runId: 'r-b-part', seq: 2, timestamp: '', timestampMs: T0 + 100, type: 'tool_started', callId: 't1', payload: { toolId: 'get_backorders' } },
    { runId: 'r-b-part', seq: 3, timestamp: '', timestampMs: T0 + 500, type: 'tool_finished', callId: 't1', durationMs: 400, payload: { toolId: 'get_backorders', status: 'success', summary: '找到 1 行欠货', workingResult: partialResult } },
    { runId: 'r-b-part', seq: 4, timestamp: '', timestampMs: T0 + 500, type: 'tool_started', callId: 't2', payload: { toolId: 'get_stock' } },
    { runId: 'r-b-part', seq: 5, timestamp: '', timestampMs: T0 + 900, type: 'tool_finished', callId: 't2', durationMs: 400, payload: { toolId: 'get_stock', status: 'unavailable', summary: '实站库存接口不可用', warnings: ['未读取到分仓库存'] } },
    { runId: 'r-b-part', seq: 6, timestamp: '', timestampMs: T0 + 1000, type: 'run_partial', payload: { finalReply: '已交付未发明细，因库存接口不可用暂未计算缺口。', workingResult: partialResult } },
  ];

  const reduced = reduceAgentRunEvents(events);
  assert.equal(reduced.status, 'partial');
  assert.equal(reduced.defaultCollapsed, false, '部分完成必须默认保持展开');
  assert.equal(reduced.hasAttentionItems, true, '库存 unavailable 必须标记为需关注');
  assert.equal(reduced.workingResult.resultRef, 'res_backorders_only');
  assert.equal(reduced.workingResult.warnings.length, 1);
  assert.equal(reduced.workingResult.rows[0].availableQty, null);
});

test('Batch B · 全部 13 项工具中文名称（含 CR-005 2 项）与 5 类数据来源标签均无英文枚举裸露', async () => {
  const { BATCH_B_TOOL_ZH, formatToolNameZh, formatDataSourceInfo, formatResultKindZh } = await loadTimelineModel();
  const HAS_CHINESE = /[\u4e00-\u9fff]/;
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;

  const expectedBatchBTools = [
    'search_documents',
    'get_stock',
    'get_backorders',
    'get_shipments',
    'lookup_tracking',
    'list_alerts',
    'calculate_shortage',
    'filter_rows',
    'summarize_rows',
    'compare_rows',
    'export_file',
    'query_erp_report',
    'run_analysis_sandbox',
  ];
  assert.equal(Object.keys(BATCH_B_TOOL_ZH).length, 13);
  for (const tid of expectedBatchBTools) {
    const label = formatToolNameZh(tid);
    assert.ok(HAS_CHINESE.test(label), `${tid} must have Chinese name, got ${label}`);
    assert.notEqual(label, tid, `${tid} must not leak raw toolId`);
  }

  const sources = ['erpnext', 'assistant_ledger', 'synthetic', 'upload', 'merged'];
  for (const src of sources) {
    const info = formatDataSourceInfo(src);
    assert.ok(HAS_CHINESE.test(info.label), `source ${src} must have Chinese label, got ${info.label}`);
    assert.notEqual(info.label.toLowerCase(), src);
  }
  assert.equal(formatDataSourceInfo('erpnext').label, 'ERP 实站数据');
  assert.equal(formatDataSourceInfo('assistant_ledger').label, '助手台账');
  assert.equal(formatDataSourceInfo('synthetic').label, '演练合成数据');
  assert.equal(formatDataSourceInfo('upload').label, '本次上传文件');
  assert.equal(formatDataSourceInfo('merged').label, '多源合并核对');

  const kinds = [
    'shortage',
    'backorders',
    'stock',
    'documents',
    'shipments',
    'tracking',
    'alerts',
    'summary',
    'comparison',
    'analytics',
    'sandbox_analysis',
  ];
  for (const k of kinds) {
    const label = formatResultKindZh(k);
    assert.ok(HAS_CHINESE.test(label), `result kind ${k} must have Chinese label`);
    assert.equal(HAS_ASCII_ENGLISH.test(label), false, `result kind ${k} leaked English: ${label}`);
  }
});

test('Batch C · awaiting_confirmation 冻结处理计时并保持展开，展示待确认状态', async () => {
  const { reduceAgentRunEvents, buildTimingDisplay } = await loadTimelineModel();
  const T0 = 1_700_000_050_000;

  const events = [
    { runId: 'r-c1', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
    { runId: 'r-c1', seq: 2, timestamp: '', timestampMs: T0 + 200, type: 'tool_started', callId: 'c1', payload: { toolId: 'prepare_draft' } },
    { runId: 'r-c1', seq: 3, timestamp: '', timestampMs: T0 + 900, type: 'tool_finished', callId: 'c1', durationMs: 700, payload: { toolId: 'prepare_draft', status: 'success', summary: '已拟制临时草稿 v1' } },
    {
      runId: 'r-c1',
      seq: 4,
      timestamp: '',
      timestampMs: T0 + 1100,
      type: 'awaiting_confirmation',
      payload: {
        confirmation: {
          confirmationId: 'conf_01',
          runId: 'r-c1',
          action: 'create_draft',
          docType: 'quotation',
          draftRef: 'draft_01',
          draftVersion: 1,
          status: 'pending',
          summary: '拟新建客户 A 报价草稿（2 行）',
          impactSummary: '仅保存草稿 docstatus=0，不提交不过账',
        },
      },
    },
  ];

  const reduced = reduceAgentRunEvents(events, { baseTiming: { acceptedAtMs: T0, totalMs: 1100, activeProcessingMs: 1100 } });
  assert.equal(reduced.status, 'awaiting_confirmation');
  assert.equal(reduced.defaultCollapsed, false, '等待确认必须保持展开');
  assert.equal(reduced.hasAttentionItems, true);
  assert.equal(reduced.pendingConfirmation.confirmationId, 'conf_01');
  assert.equal(reduced.pendingConfirmation.status, 'pending');
  assert.equal(reduced.hasVerifiedWrite, false);

  // Even when wall clock advances 30 seconds later, timer remains frozen during waiting
  const display = buildTimingDisplay(reduced, { nowMs: T0 + 31_100 });
  assert.equal(display.isFrozen, true);
  assert.equal(display.activeProcessingLabel, '1.1 秒');
  assert.match(display.headline, /等待确认/);
});

test('Batch C · PRD 6.6 #4 诚实性校验：模型声称已保存但无 write_verified 证据时 hasVerifiedWrite 必须为 false', async () => {
  const { reduceAgentRunEvents } = await loadTimelineModel();
  const T0 = 1_700_000_060_000;

  const events = [
    { runId: 'r-c-lie', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
    {
      runId: 'r-c-lie',
      seq: 2,
      timestamp: '',
      timestampMs: T0 + 1200,
      type: 'run_completed',
      payload: { finalReply: '报价草稿 SAL-QTN-20261222-9999 已保存成功！' },
    },
  ];

  const reduced = reduceAgentRunEvents(events);
  assert.equal(reduced.hasVerifiedWrite, false, '无 write_verified 事件绝不能视为已保存');
  assert.equal(reduced.writeVerification, null);
});

test('Batch C · 收到 write_verified(verified=true) 时 hasVerifiedWrite 为 true 且提取真实单号', async () => {
  const { reduceAgentRunEvents } = await loadTimelineModel();
  const T0 = 1_700_000_070_000;

  const events = [
    { runId: 'r-c-ok', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'deterministic' } },
    {
      runId: 'r-c-ok',
      seq: 2,
      timestamp: '',
      timestampMs: T0 + 500,
      type: 'write_verified',
      payload: {
        docType: 'quotation',
        docId: 'SAL-QTN-20261222-0001',
        version: 1,
        verified: true,
        docstatus: 0,
        grandTotal: '365.00',
        lineCount: 2,
        summary: '已通过 ERP 原生读取核验单号与金额一致',
      },
    },
    { runId: 'r-c-ok', seq: 3, timestamp: '', timestampMs: T0 + 600, type: 'run_completed', payload: { finalReply: '已创建草稿 SAL-QTN-20261222-0001。' } },
  ];

  const reduced = reduceAgentRunEvents(events);
  assert.equal(reduced.hasVerifiedWrite, true);
  assert.equal(reduced.writeVerification.docId, 'SAL-QTN-20261222-0001');
  assert.equal(reduced.writeVerification.verified, true);
  assert.equal(reduced.writeVerification.docstatus, 0);
});

test('Batch C · 全部 8 项工具与确认状态纯中文校验，无英文内部枚举裸露', async () => {
  const { BATCH_C_TOOL_ZH, formatToolNameZh, formatConfirmationStatusZh } = await loadTimelineModel();
  const HAS_CHINESE = /[\u4e00-\u9fff]/;
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;

  const expectedTools = [
    'parse_order',
    'check_purchase_image',
    'build_bilingual_order',
    'suggest_restock',
    'prepare_draft',
    'validate_draft',
    'create_draft',
    'update_draft',
  ];
  assert.equal(Object.keys(BATCH_C_TOOL_ZH).length, 8);
  for (const tid of expectedTools) {
    const label = formatToolNameZh(tid);
    assert.ok(HAS_CHINESE.test(label), `${tid} must have Chinese label`);
    assert.equal(HAS_ASCII_ENGLISH.test(label), false, `${tid} leaked English: ${label}`);
  }

  const statuses = ['pending', 'confirmed', 'executed', 'cancelled', 'expired', 'invalidated', 'pending_verification'];
  for (const st of statuses) {
    const zh = formatConfirmationStatusZh(st);
    assert.ok(HAS_CHINESE.test(zh), `confirmation status ${st} must have Chinese label`);
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `confirmation status ${st} leaked English: ${zh}`);
  }
});

test('Batch D · page_action（navigated/blocked_unsaved/human_takeover）正确归并且绝不将页面跳转或填表当成已保存', async () => {
  const { reduceAgentRunEvents, formatPageActionStatusZh } = await loadTimelineModel();
  const T0 = 1_700_000_080_000;

  // Scenario 1: open_erp_view navigated updates pending_client_ack in-place via callId, hasVerifiedWrite MUST remain false
  const navReduced = reduceAgentRunEvents([
    { runId: 'r-d1', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'deterministic' } },
    {
      runId: 'r-d1',
      seq: 2,
      timestamp: '',
      timestampMs: T0 + 200,
      type: 'tool_finished',
      callId: 'p1',
      durationMs: 120,
      payload: {
        toolId: 'open_erp_view',
        status: 'success',
        summary: '已准备定位单据 SAL-QTN-20261222-0001',
        pageAction: {
          callId: 'p1',
          action: 'open_erp_view',
          doctype: 'Quotation',
          docname: 'SAL-QTN-20261222-0001',
          erpRoute: ['Form', 'Quotation', 'SAL-QTN-20261222-0001'],
          nativeTodoNote: '请在打开的原 ERP 单据页面由有权人员办理审批/提交',
          status: 'pending_client_ack',
        },
      },
    },
    {
      runId: 'r-d1',
      seq: 3,
      timestamp: '',
      timestampMs: T0 + 400,
      type: 'page_action',
      callId: 'p1',
      payload: { action: 'open_erp_view', status: 'navigated', detail: '已打开原单页面' },
    },
    { runId: 'r-d1', seq: 4, timestamp: '', timestampMs: T0 + 500, type: 'run_completed', payload: { finalReply: '已定位页面。' } },
  ]);

  assert.equal(navReduced.pageActions.length, 1, '同 callId 的 page_action 应原位更新不重复');
  assert.equal(navReduced.pageActions[0].status, 'navigated');
  assert.equal(navReduced.pageActions[0].docname, 'SAL-QTN-20261222-0001');
  assert.equal(navReduced.hasVerifiedWrite, false, '页面跳转/填表绝不能把 hasVerifiedWrite 置为 true');
  assert.equal(navReduced.writeVerification, null);

  // Scenario 2: blocked_unsaved & human_takeover keep timeline expanded and preserve details
  const blockedReduced = reduceAgentRunEvents([
    { runId: 'r-d2', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'deterministic' } },
    {
      runId: 'r-d2',
      seq: 2,
      timestamp: '',
      timestampMs: T0 + 300,
      type: 'page_action',
      callId: 'p2',
      payload: { action: 'open_erp_view', status: 'blocked_unsaved', detail: '当前表单有未保存修改，已暂停跳转以保护内容。' },
    },
    {
      runId: 'r-d2',
      seq: 3,
      timestamp: '',
      timestampMs: T0 + 450,
      type: 'page_action',
      callId: 'p3',
      payload: { action: 'human_takeover', status: 'human_takeover', detail: '用户手动接管表单编辑' },
    },
    { runId: 'r-d2', seq: 4, timestamp: '', timestampMs: T0 + 500, type: 'run_completed', payload: { finalReply: '已保护未保存表单。' } },
  ]);

  assert.equal(blockedReduced.pageActions.length, 2);
  assert.equal(blockedReduced.pageActions[0].status, 'blocked_unsaved');
  assert.equal(blockedReduced.pageActions[1].status, 'human_takeover');
  assert.equal(blockedReduced.defaultCollapsed, false, '未保存拦截/人工接管必须保持展开');
  assert.equal(blockedReduced.hasVerifiedWrite, false);

  const HAS_ASCII_ENGLISH = /[A-Za-z]/;
  for (const st of ['pending_client_ack', 'navigated', 'blocked_unsaved', 'human_takeover', 'failed']) {
    const zh = formatPageActionStatusZh(st);
    assert.ok(zh.length > 0);
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `page_action status ${st} leaked English: ${zh}`);
  }
});

test('Batch D / CR-005 · 全部 36 项工具均具备纯中文动作名称（含 query_erp_report 与 run_analysis_sandbox，无英文 toolId 裸露）', async () => {
  const { ALL_TOOL_ZH, BATCH_D_TOOL_ZH, formatToolNameZh } = await loadTimelineModel();
  const { AGENT_TOOL_ZH, formatAgentToolName } = await loadZhLabels();
  const HAS_CHINESE = /[\u4e00-\u9fff]/;

  assert.equal(Object.keys(BATCH_D_TOOL_ZH).length, 3);
  assert.equal(formatToolNameZh('read_shortcut'), '读取个人快捷指令');
  assert.equal(formatToolNameZh('read_procedure'), '读取企业操作模板');
  assert.equal(formatToolNameZh('open_erp_view'), '定位 ERP 页面');
  assert.equal(formatToolNameZh('query_erp_report'), '查询受控业务报表');
  assert.equal(formatToolNameZh('run_analysis_sandbox'), '受控内存数据分析');
  assert.equal(formatAgentToolName('query_erp_report'), '查询受控业务报表');
  assert.equal(formatAgentToolName('run_analysis_sandbox'), '受控内存数据分析');

  const allKeys = Object.keys(ALL_TOOL_ZH).sort();
  const zhKeys = Object.keys(AGENT_TOOL_ZH).sort();
  assert.equal(allKeys.length, 36, `timelineModel 目录应覆盖全部 36 项受控工具，当前为 ${allKeys.length}`);
  assert.equal(zhKeys.length, 36, `zhLabels 目录应覆盖全部 36 项受控工具，当前为 ${zhKeys.length}`);
  assert.deepEqual(allKeys, zhKeys, 'timelineModel 与 zhLabels 的 36 项工具键集必须完全一致');

  for (const tid of allKeys) {
    const label = formatToolNameZh(tid);
    const zhLabel = formatAgentToolName(tid);
    assert.ok(HAS_CHINESE.test(label), `${tid} must have Chinese name in timelineModel`);
    assert.ok(HAS_CHINESE.test(zhLabel), `${tid} must have Chinese name in zhLabels`);
    assert.notEqual(label, tid, `${tid} must not leak raw toolId in timelineModel`);
    assert.notEqual(zhLabel, tid, `${tid} must not leak raw toolId in zhLabels`);
    assert.equal(label, zhLabel, `${tid} 中文名在 timelineModel 与 zhLabels 中必须保持一致`);
  }
});

test('Batch D · copilot_embed.js 桥接契约（erp:session_sync、erp:open_erp_view、is_dirty 保护、权限页直达与 T(zh,en) 零混杂）', () => {
  const src = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js'),
    'utf8',
  );
  assert.ok(src.includes('erp:session_sync'), 'copilot_embed.js must handle erp:session_sync');
  assert.ok(src.includes('erp:open_erp_view'), 'copilot_embed.js must handle erp:open_erp_view');
  assert.ok(src.includes('erp:page_action_result'), 'copilot_embed.js must emit erp:page_action_result');
  assert.ok(src.includes('is_dirty'), 'copilot_embed.js must protect unsaved forms via is_dirty()');
  assert.ok(src.includes('blocked_unsaved'), 'copilot_embed.js must report blocked_unsaved when dirty');
  assert.ok(src.includes('data-agent-tab="agent_permissions"'), 'settings popover must link to agent_permissions');

  const HAS_ASCII_ENGLISH = /[A-Za-z]/;
  const HAS_CHINESE = /[\u4e00-\u9fff]/;
  const pairRe = /\bT\(\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\)/g;
  let count = 0;
  for (const match of src.matchAll(pairRe)) {
    count += 1;
    const [, zh, en] = match;
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `copilot_embed.js T() zh arg must have zero English: ${zh}`);
    assert.equal(HAS_CHINESE.test(en), false, `copilot_embed.js T() en arg must have zero Chinese: ${en}`);
  }
  assert.ok(count >= 20, `Expected >= 20 T(zh, en) pairs in copilot_embed.js, found ${count}`);
});

test('CR-003 · 静态契约：移除旧版固定工作流视图、清理顶栏技术小标签、设置弹窗 6 项治理入口与操作记忆闭环', () => {
  const sidebarSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentSessionSidebar.tsx'),
    'utf8',
  );
  const commandCenterSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/UnifiedCommandCenter.tsx'),
    'utf8',
  );
  const workspaceSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentChatWorkspace.tsx'),
    'utf8',
  );
  const timelineSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentRunTimeline.tsx'),
    'utf8',
  );
  const topbarSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/TopStatusBar.tsx'),
    'utf8',
  );
  const clientSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/api/client.ts'),
    'utf8',
  );
  const copilotSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js'),
    'utf8',
  );

  // 1. Legacy fixed workflow view & switcher completely removed
  for (const [label, src] of [
    ['AgentSessionSidebar.tsx', sidebarSrc],
    ['UnifiedCommandCenter.tsx', commandCenterSrc],
    ['AgentChatWorkspace.tsx', workspaceSrc],
  ]) {
    assert.equal(src.includes('切换到旧版固定工作流视图'), false, `${label} must not contain legacy switch text`);
    assert.equal(src.includes('legacyMode'), false, `${label} must not contain legacyMode`);
    assert.equal(src.includes('onSwitchLegacy'), false, `${label} must not contain onSwitchLegacy`);
  }

  // 2. TopStatusBar removes technical/governance badges on main conversation page
  for (const forbidden of ['工作流工坊', '受控沙盒', 'ERP 内核', '★ 智能对话中枢', '审批策略：', '主动预警：']) {
    assert.equal(topbarSrc.includes(forbidden), false, `TopStatusBar.tsx must not render badge: ${forbidden}`);
  }
  assert.ok(
    topbarSrc.includes('embedMode === "main" && activeTab === "command"') && topbarSrc.includes('return null'),
    'TopStatusBar.tsx must return null when embedded on command tab',
  );

  // 3. copilot_embed.js settings popover exposes all 6 data-agent-tab entries + /health summary + strict T(zh, en)
  for (const tab of ['agent_permissions', 'models', 'governance', 'evolution', 'computer_use', 'alerts']) {
    assert.ok(
      copilotSrc.includes(`data-agent-tab="${tab}"`),
      `copilot_embed.js settings popover must include data-agent-tab="${tab}"`,
    );
  }
  assert.ok(copilotSrc.includes('${AGENT_API_BASE}/health'), 'copilot_embed.js must fetch /health for settings summary');
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;
  const HAS_CHINESE = /[\u4e00-\u9fff]/;
  const pairRe = /\bT\(\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\)/g;
  for (const match of copilotSrc.matchAll(pairRe)) {
    const [, zh, en] = match;
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `CR-003 copilot_embed.js T() zh arg must have zero English: ${zh}`);
    assert.equal(HAS_CHINESE.test(en), false, `CR-003 copilot_embed.js T() en arg must have zero Chinese: ${en}`);
  }

  // 4. In-conversation save-memory loop & API contract
  assert.ok(clientSrc.includes('/save-memory'), 'client.ts must call save-memory endpoint');
  assert.ok(clientSrc.includes('/api/v2/agent/memories'), 'client.ts must call memories endpoint');
  assert.ok(timelineSrc.includes('存为操作记忆'), 'AgentRunTimeline.tsx must provide save-as-memory button');
  assert.ok(workspaceSrc.includes('我的操作记忆'), 'AgentChatWorkspace.tsx must group personal memories inside examples');
});

test('CR-004 · 静态契约：历史会话列表每条记录右侧具备独立删除按钮与防误触内联确认', () => {
  const sidebarSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentSessionSidebar.tsx'),
    'utf8',
  );
  const workspaceSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentChatWorkspace.tsx'),
    'utf8',
  );
  const clientSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/api/client.ts'),
    'utf8',
  );

  assert.ok(sidebarSrc.includes('onDeleteSession'), 'AgentSessionSidebar must accept onDeleteSession');
  assert.ok(sidebarSrc.includes('agent-session-del-btn'), 'AgentSessionSidebar must render right-side delete button');
  assert.ok(sidebarSrc.includes('e.stopPropagation()'), 'Delete button must stop click propagation');
  assert.ok(workspaceSrc.includes('handleDeleteSession'), 'AgentChatWorkspace must wire handleDeleteSession');
  assert.ok(clientSrc.includes('deleteAgentSession') && clientSrc.includes('method: "DELETE"'), 'client.ts must call DELETE session endpoint');
});

test('CR-005 · analytics 与 sandbox_analysis 结果类型、新字段纯中文映射、时间线归并与结果画布契约', async () => {
  const { reduceAgentRunEvents, formatResultKindZh, RESULT_KIND_ZH: TIMELINE_RESULT_KIND_ZH } = await loadTimelineModel();
  const {
    RESULT_KIND_ZH,
    formatResultKind,
    formatFieldLabel,
    formatResultMetricLabel,
    formatDocstatusBasis,
    formatDocTypeLabel,
    formatReportNameLabel,
    formatResultMetricValue,
    formatDataSourceBadge,
  } = await loadZhLabels();
  const HAS_CHINESE = /[\u4e00-\u9fff]/;
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;

  // 1. Both result kind dictionaries support analytics & sandbox_analysis with zero English
  assert.equal(formatResultKind('analytics'), '受控业务报表');
  assert.equal(formatResultKind('sandbox_analysis'), '内存数据分析');
  assert.equal(formatResultKindZh('analytics'), '受控业务报表');
  assert.equal(formatResultKindZh('sandbox_analysis'), '内存数据分析');
  assert.deepEqual(
    Object.keys(RESULT_KIND_ZH).sort(),
    Object.keys(TIMELINE_RESULT_KIND_ZH).sort(),
    'zhLabels 与 timelineModel 的结果类型键集必须一致',
  );
  for (const kind of Object.keys(RESULT_KIND_ZH)) {
    const label = formatResultKind(kind);
    assert.ok(HAS_CHINESE.test(label), `result kind ${kind} must have Chinese label`);
    assert.equal(HAS_ASCII_ENGLISH.test(label), false, `result kind ${kind} leaked English: ${label}`);
  }

  // 2. All 8 CR-005 new fields & metrics map to pure Chinese
  const expectedNewFields = {
    docstatusBasis: '单据状态口径',
    doctype: '单据类型',
    reportName: '报表名称',
    isReturn: '是否退货',
    netTotal: '不含税金额',
    returnRate: '退货率',
    growthPct: '环比变化',
    orderCount: '订单数',
  };
  for (const [key, expectedZh] of Object.entries(expectedNewFields)) {
    assert.equal(formatFieldLabel(key), expectedZh, `FIELD_ZH.${key} must equal ${expectedZh}`);
    assert.equal(formatResultMetricLabel(key), expectedZh, `RESULT_METRIC_ZH.${key} must equal ${expectedZh}`);
    assert.equal(HAS_ASCII_ENGLISH.test(expectedZh), false);
  }

  // 3. Value formatters eliminate English enums for docstatusBasis / doctype / reportName / isReturn / source
  for (const basis of ['submitted_only', 'draft_only', 'cancelled_only', 'all', 'non_cancelled', '1']) {
    const zh = formatDocstatusBasis(basis);
    assert.ok(HAS_CHINESE.test(zh), `docstatusBasis ${basis} must map to Chinese`);
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `docstatusBasis ${basis} leaked English: ${zh}`);
  }
  assert.equal(formatDocTypeLabel('Sales Order'), '销售订单');
  assert.equal(formatDocTypeLabel('Sales Invoice'), '销售发票');
  assert.equal(formatReportNameLabel('Sales Analytics'), '销售分析表');
  assert.equal(formatResultMetricValue('isReturn', true), '是（退货）');
  assert.equal(formatResultMetricValue('isReturn', false), '否');
  assert.equal(formatResultMetricValue('doctype', 'Sales Invoice'), '销售发票');
  assert.equal(formatDataSourceBadge('erpnext').label, 'ERP 实站数据');
  assert.equal(formatDataSourceBadge('synthetic').label, '演练合成数据');
  assert.equal(formatDataSourceBadge('merged').label, '多源合并核对');
  assert.equal(formatDataSourceBadge('merged', 'merged').label, '多源合并核对');

  // 4. Timeline reduction merges query_erp_report (analytics) -> run_analysis_sandbox (sandbox_analysis) -> export_file cleanly
  const T0 = 1_700_000_090_000;
  const analyticsResult = {
    resultRef: 'res_analytics_01',
    kind: 'analytics',
    title: '客户 A 本月销售发票明细',
    source: 'erpnext',
    coverage: '当前账号授权公司 · 2026-12-01 至 2026-12-23',
    asOf: '2026-12-23 08:30:00',
    docstatusBasis: 'submitted_only',
    complete: true,
    columns: [
      { key: 'docId', label: '单据编号', kind: 'doc_link' },
      { key: 'doctype', label: '单据类型', kind: 'text' },
      { key: 'netTotal', label: '不含税金额', kind: 'money', align: 'right' },
      { key: 'isReturn', label: '是否退货', kind: 'text' },
    ],
    rows: [
      { docId: 'SAL-ORD-20261220-0001', doctype: 'Sales Invoice', netTotal: '12000.00', isReturn: false },
    ],
    summary: { doctype: 'Sales Invoice', orderCount: 1, netTotal: '12000.00', docstatusBasis: 'submitted_only' },
  };
  const sandboxResult = {
    resultRef: 'res_sandbox_01',
    kind: 'sandbox_analysis',
    title: '客户 A 销售环比与退货率分析',
    source: 'merged',
    sourceLabel: 'ERP 实站数据合并核对',
    coverage: '2026-11 与 2026-12 已提交销售发票',
    asOf: '2026-12-23 08:30:05',
    complete: true,
    columns: [
      { key: 'period', label: '统计周期', kind: 'text' },
      { key: 'orderCount', label: '订单数', kind: 'number', align: 'right' },
      { key: 'netTotal', label: '不含税金额', kind: 'money', align: 'right' },
      { key: 'returnRate', label: '退货率', kind: 'text', align: 'right' },
      { key: 'growthPct', label: '环比变化', kind: 'text', align: 'right' },
    ],
    rows: [
      { period: '2026-12', orderCount: 12, netTotal: '18500.00', returnRate: '2.5%', growthPct: '+14.2%' },
    ],
    summary: {
      docstatusBasis: 'submitted_only',
      orderCount: 12,
      netTotal: '18500.00',
      returnRate: '2.5%',
      growthPct: '+14.2%',
    },
  };
  const exportArtifact = {
    exportId: 'exp_sandbox_01',
    filename: '客户A销售环比分析.xlsx',
    format: 'xlsx',
    downloadUrl: '/api/v2/agent/exports/exp_sandbox_01',
    rowCount: 1,
    source: 'merged',
  };

  const reduced = reduceAgentRunEvents([
    { runId: 'r-cr005', seq: 1, timestamp: '', timestampMs: T0, type: 'run_started', payload: { executionMode: 'llm' } },
    { runId: 'r-cr005', seq: 2, timestamp: '', timestampMs: T0 + 100, type: 'tool_started', callId: 'c1', payload: { toolId: 'query_erp_report' } },
    {
      runId: 'r-cr005',
      seq: 3,
      timestamp: '',
      timestampMs: T0 + 700,
      type: 'tool_finished',
      callId: 'c1',
      durationMs: 600,
      payload: { toolId: 'query_erp_report', status: 'success', summary: '读取 12 条已提交销售单据', workingResult: analyticsResult },
    },
    { runId: 'r-cr005', seq: 4, timestamp: '', timestampMs: T0 + 750, type: 'tool_started', callId: 'c2', payload: { toolId: 'run_analysis_sandbox' } },
    {
      runId: 'r-cr005',
      seq: 5,
      timestamp: '',
      timestampMs: T0 + 1150,
      type: 'tool_finished',
      callId: 'c2',
      durationMs: 400,
      payload: { toolId: 'run_analysis_sandbox', status: 'success', summary: '完成环比与退货率计算', workingResult: sandboxResult },
    },
    { runId: 'r-cr005', seq: 6, timestamp: '', timestampMs: T0 + 1150, type: 'tool_started', callId: 'c3', payload: { toolId: 'export_file' } },
    {
      runId: 'r-cr005',
      seq: 7,
      timestamp: '',
      timestampMs: T0 + 1450,
      type: 'tool_finished',
      callId: 'c3',
      durationMs: 300,
      payload: { toolId: 'export_file', status: 'success', summary: '客户A销售环比分析.xlsx', exportArtifact },
    },
    { runId: 'r-cr005', seq: 8, timestamp: '', timestampMs: T0 + 1550, type: 'run_completed', payload: { finalReply: '已完成客户 A 销售环比与退货率分析，不含税金额 18500.00。' } },
  ]);

  assert.equal(reduced.status, 'completed');
  assert.equal(reduced.hasVerifiedWrite, false);
  assert.equal(reduced.toolCalls.length, 3);
  assert.deepEqual(
    reduced.toolCalls.map((t) => t.zhName),
    ['查询受控业务报表', '受控内存数据分析', '导出文件'],
  );
  assert.equal(reduced.workingResult.kind, 'sandbox_analysis');
  assert.equal(reduced.workingResult.resultRef, 'res_sandbox_01');
  assert.equal(reduced.workingResult.summary.docstatusBasis, 'submitted_only');
  assert.equal(reduced.exports.length, 1);
  assert.equal(reduced.exports[0].exportId, 'exp_sandbox_01');

  // 5. Static contract check on AgentResultTableCard.tsx
  const tableCardSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentResultTableCard.tsx'),
    'utf8',
  );
  assert.ok(tableCardSrc.includes('formatResultKind'), 'AgentResultTableCard must render Chinese result kind badge');
  assert.ok(tableCardSrc.includes('formatDataSourceBadge'), 'AgentResultTableCard must render Chinese data source badge');
  assert.ok(tableCardSrc.includes('formatDocstatusBasis'), 'AgentResultTableCard must format docstatusBasis in Chinese');
  assert.ok(tableCardSrc.includes('单据状态口径：'), 'AgentResultTableCard must display docstatusBasis strip when present');
  assert.ok(tableCardSrc.includes('formatResultMetricValue'), 'AgentResultTableCard must format summary values without English enums');
});

test('CR-006 · 阶段一静态契约：彻底移除 1180px 单列跳顶规则，中窄屏永久锁定左会话栏 + 右侧画布覆盖抽屉', () => {
  const cssSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/styles/tokens.css'),
    'utf8',
  );
  const workspaceSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentChatWorkspace.tsx'),
    'utf8',
  );

  // 1. Forbidden 1180px 1fr fallback for .agent-v21-shell.with-canvas MUST be completely removed
  const forbiddenBlockRe = /@media\s*\(max-width:\s*1180px\)\s*\{[\s\S]*?\.agent-v21-shell\.with-canvas[\s\S]*?grid-template-columns:\s*1fr/;
  assert.equal(
    forbiddenBlockRe.test(cssSrc),
    false,
    'tokens.css must NOT collapse .agent-v21-shell.with-canvas to 1fr under @media (max-width: 1180px)',
  );

  // 2. < 1280px keeps 2-column fixed left session rail + overlay drawer for .agent-right-canvas-wrap
  const narrowMatch = cssSrc.match(/@media\s*\(max-width:\s*1279px\)\s*\{([\s\S]*?)\n\}/);
  assert.ok(narrowMatch, 'tokens.css must define @media (max-width: 1279px) overlay drawer rule');
  const narrowBlock = narrowMatch[1];
  assert.ok(
    narrowBlock.includes('.agent-v21-shell.with-canvas') &&
      narrowBlock.includes('grid-template-columns: 224px minmax(0, 1fr)'),
    '< 1280px must keep 2-column grid (224px minmax(0, 1fr)) when canvas is open',
  );
  assert.ok(
    narrowBlock.includes('.agent-v21-shell.sidebar-collapsed.with-canvas') &&
      narrowBlock.includes('grid-template-columns: 52px minmax(0, 1fr)'),
    '< 1280px must keep 2-column collapsed grid (52px minmax(0, 1fr)) when canvas is open',
  );
  assert.ok(
    narrowBlock.includes('position: relative'),
    '< 1280px .agent-v21-shell.with-canvas must set position: relative',
  );
  assert.ok(
    narrowBlock.includes('.agent-right-canvas-wrap') &&
      narrowBlock.includes('position: absolute') &&
      narrowBlock.includes('z-index: 25') &&
      narrowBlock.includes('width: min(520px, calc(100% - 236px))') &&
      narrowBlock.includes('width: min(560px, calc(100% - 64px))'),
    '< 1280px .agent-right-canvas-wrap must render as overlay drawer with expected widths and z-index',
  );

  // 3. AgentChatWorkspace supports backdrop close and has removed floating drawer mode (CR-007)
  assert.ok(workspaceSrc.includes('agent-canvas-backdrop'), 'AgentChatWorkspace must render overlay backdrop for narrow screens');
  assert.equal(workspaceSrc.includes('mode === "drawer"'), false, 'AgentChatWorkspace must remove floating drawer mode');
});

test('CR-006 · 阶段二静态与字典契约：外部智能体连接器治理页、36+1 工具映射与纯中文零枚举裸露', async () => {
  const {
    AGENT_TOOL_ZH,
    CONNECTOR_TOOL_ZH,
    formatAgentToolName,
    formatConnectorProtocol,
    formatConnectorTokenStatus,
    formatConnectorClientHint,
    formatConnectorAuditStatus,
    formatConfirmationStatus,
  } = await loadZhLabels();

  const HAS_CHINESE = /[\u4e00-\u9fff]/;
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;

  // 1. All 36 existing governed tools + get_confirmation_status have pure Chinese labels
  const toolKeys = Object.keys(AGENT_TOOL_ZH);
  assert.equal(toolKeys.length, 36, `AGENT_TOOL_ZH must keep all 36 governed tools, got ${toolKeys.length}`);
  for (const tid of toolKeys) {
    const zh = formatAgentToolName(tid);
    assert.ok(HAS_CHINESE.test(zh), `Tool ${tid} must map to Chinese, got ${zh}`);
    assert.notEqual(zh, tid, `Tool ${tid} must not leak raw toolId`);
  }
  assert.equal(CONNECTOR_TOOL_ZH.get_confirmation_status, '查询草稿确认状态');
  assert.equal(formatAgentToolName('get_confirmation_status'), '查询草稿确认状态');
  assert.equal(HAS_ASCII_ENGLISH.test(formatAgentToolName('get_confirmation_status')), false);

  // 2. Connector protocol, token status, audit status, confirmation status & client hints
  assert.equal(formatConnectorProtocol('mcp'), 'MCP 连接器');
  assert.equal(formatConnectorProtocol('openapi'), 'OpenAPI 接口');
  assert.equal(formatConnectorTokenStatus('active'), '有效');
  assert.equal(formatConnectorTokenStatus('revoked'), '已吊销');
  for (const st of ['active', 'revoked', 'expired']) {
    const zh = formatConnectorTokenStatus(st);
    assert.ok(HAS_CHINESE.test(zh));
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `token status ${st} leaked English: ${zh}`);
  }
  assert.equal(formatConnectorClientHint('antigravity'), 'Antigravity');
  assert.equal(formatConnectorClientHint('codex'), 'Codex');
  assert.equal(formatConnectorClientHint('minimax_code'), 'MiniMax Code');
  assert.equal(formatConnectorClientHint('workbuddy'), 'WorkBuddy');
  assert.equal(formatConnectorClientHint('other'), '其他外部智能体');

  for (const st of ['ok', 'awaiting_human_confirmation', 'denied', 'rate_limited', 'failed']) {
    const info = formatConnectorAuditStatus(st);
    assert.ok(HAS_CHINESE.test(info.text), `audit status ${st} must map to Chinese`);
    assert.equal(HAS_ASCII_ENGLISH.test(info.text), false, `audit status ${st} leaked English: ${info.text}`);
  }
  for (const st of ['pending', 'executed', 'cancelled', 'expired', 'failed', 'pending_verification']) {
    const zh = formatConfirmationStatus(st);
    assert.ok(HAS_CHINESE.test(zh), `confirmation status ${st} must map to Chinese`);
    assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `confirmation status ${st} leaked English: ${zh}`);
  }

  // 3. Static contract on AgentPermissionsPanel.tsx & client.ts
  const panelSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentPermissionsPanel.tsx'),
    'utf8',
  );
  const clientSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/api/client.ts'),
    'utf8',
  );

  assert.ok(panelSrc.includes('外部智能体连接器'), 'AgentPermissionsPanel must expose external agent connector tab');
  assert.ok(panelSrc.includes('岗位权限与工具策略'), 'AgentPermissionsPanel must expose role policy tab');
  assert.ok(panelSrc.includes('listConnectorTokens'), 'AgentPermissionsPanel must load connector tokens');
  assert.ok(panelSrc.includes('createConnectorToken'), 'AgentPermissionsPanel must support issuing connector tokens');
  assert.ok(panelSrc.includes('revokeConnectorToken'), 'AgentPermissionsPanel must support revoking connector tokens');
  assert.ok(panelSrc.includes('listConnectorConfirmations'), 'AgentPermissionsPanel must load external pending confirmations');
  assert.ok(panelSrc.includes('decideAgentConfirmation'), 'AgentPermissionsPanel must reuse decideAgentConfirmation');
  assert.ok(panelSrc.includes('listConnectorAuditLogs'), 'AgentPermissionsPanel must load external connector audit logs');
  assert.ok(
    panelSrc.includes('readBackVerified === true') && panelSrc.includes('resultDocId'),
    'AgentPermissionsPanel must enforce readBackVerified && resultDocId honesty guard',
  );
  assert.ok(panelSrc.includes('mcpServers'), 'AgentPermissionsPanel must render copyable MCP JSON snippet');
  assert.equal(panelSrc.includes('window.confirm'), false, 'AgentPermissionsPanel must never use window.confirm');
  for (const fn of [
    'formatConnectorProtocol',
    'formatConnectorTokenStatus',
    'formatConnectorAuditStatus',
    'formatConnectorClientHint',
    'formatConfirmationStatus',
    'formatAgentToolName',
  ]) {
    assert.ok(panelSrc.includes(fn), `AgentPermissionsPanel must use ${fn} to avoid leaking raw English enums`);
  }

  assert.ok(clientSrc.includes('/api/v2/agent/connector/tokens'), 'client.ts must wire connector tokens route');
  assert.ok(clientSrc.includes('/api/v2/agent/connector/audit'), 'client.ts must wire connector audit route');
  assert.ok(clientSrc.includes('/api/v2/agent/connector/confirmations'), 'client.ts must wire connector confirmations route');
});

test('CR-007 · 静态契约：全站列表固定列宽与省略号截断 + 前后端彻底移除悬浮对话抽屉与悬浮球', () => {
  // 1. FloatingDrawerView.tsx and FloatingOrb.tsx are physically deleted
  assert.equal(
    fs.existsSync(path.join(ROOT, 'agent_web/src/components/FloatingDrawerView.tsx')),
    false,
    'FloatingDrawerView.tsx must be physically deleted',
  );
  assert.equal(
    fs.existsSync(path.join(ROOT, 'agent_web/src/components/FloatingOrb.tsx')),
    false,
    'FloatingOrb.tsx must be physically deleted',
  );

  // 2. Zero forbidden floating drawer / orb symbols across frontend & erpnext_zh files
  const checkedFiles = [
    'apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css',
    'apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js',
    'apps/erpnext_zh/erpnext_zh/public/js/agent_ghost_cursor.js',
    'agent_web/src/App.tsx',
    'agent_web/src/components/TopStatusBar.tsx',
    'agent_web/src/components/UnifiedCommandCenter.tsx',
    'agent_web/src/components/agent/AgentChatWorkspace.tsx',
    'agent_web/src/styles/tokens.css',
    'agent_web/src/state/session.tsx',
  ];
  const forbiddenTokens = [
    'hw-copilot-drawer',
    'hw-copilot-orb',
    'FloatingDrawerView',
    'FloatingOrb',
    '悬浮对话抽屉',
    '智能助手悬浮窗',
    '常驻悬浮智能助手',
    'embed === "drawer"',
    'embedMode === "drawer"',
    'mode === "drawer"',
    'drawer-mode',
    'agent-drawer-quote-bar',
  ];
  const contents = {};
  for (const rel of checkedFiles) {
    const src = fs.readFileSync(path.join(ROOT, rel), 'utf8');
    contents[rel] = src;
    for (const token of forbiddenTokens) {
      assert.equal(src.includes(token), false, `${rel} must not contain forbidden token: ${token}`);
    }
  }

  // 3. erp_v2_theme.css: disable fit-content on .list-row-container, priority name widths, ellipsis & .hw-recent table
  const cssSrc = contents['apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css'];
  assert.ok(
    cssSrc.includes('.layout-main-section-wrapper:not(.disable-scrolling) .frappe-list .result-container .result .list-row-container') &&
      cssSrc.includes('width: 100% !important;') &&
      cssSrc.includes('min-width: var(--hw-list-min-width, 960px) !important;'),
    'erp_v2_theme.css must override .list-row-container width to disable fit-content and use --hw-list-min-width',
  );
  assert.equal(cssSrc.includes('width: fit-content'), false, 'erp_v2_theme.css must not use width: fit-content');

  for (const field of ['customer_name', 'supplier_name', 'from_warehouse', 'to_warehouse', 'set_warehouse', 'warehouse']) {
    assert.ok(
      cssSrc.includes(`[data-fieldname="${field}"]`),
      `erp_v2_theme.css must configure priority fixed-ratio width for [data-fieldname="${field}"]`,
    );
  }
  assert.ok(
    cssSrc.includes('flex: 2 1 0px !important;') && cssSrc.includes('min-width: 168px !important;'),
    'erp_v2_theme.css must allocate priority flex: 2 1 0px and min-width: 168px to name columns',
  );
  assert.ok(
    cssSrc.includes('.list-row-col > span') &&
      cssSrc.includes('text-overflow: ellipsis !important;') &&
      cssSrc.includes('min-width: 0 !important;'),
    'erp_v2_theme.css must enforce single-line ellipsis and min-width: 0 on list cell inner text',
  );
  assert.ok(
    cssSrc.includes('.hw-recent table') && cssSrc.includes('table-layout: fixed !important;'),
    'erp_v2_theme.css must set table-layout: fixed on .hw-recent table',
  );

  // 4. copilot_embed.js: disable apply_column_widths, compute --hw-list-min-width, keep unified main entry only
  const copilotSrc = contents['apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js'];
  assert.ok(
    copilotSrc.includes('apply_column_widths = function disabledApplyColumnWidths()'),
    'copilot_embed.js must disable Frappe apply_column_widths',
  );
  assert.ok(
    copilotSrc.includes('--hw-list-min-width'),
    'copilot_embed.js must compute and write --hw-list-min-width on list result container',
  );
  assert.ok(copilotSrc.includes('data-copilot="main"'), 'copilot_embed.js must retain unified Command Center button');
  assert.equal(copilotSrc.includes('data-copilot="drawer"'), false, 'copilot_embed.js must remove floating drawer button');
});

test('CR-008 · 静态与标签契约：zhLabels 库存锁仓纯中文字段映射、可编辑台账表头顺序、零悬浮球残留', async () => {
  const { FIELD_ZH, formatFieldLabel, formatResultMetricLabel } = await loadZhLabels();
  const expectedFields = {
    impaCode: 'IMPA码',
    shortName: '简名',
    taxInclusiveRate: '含税单价',
    reservedStockQty: '锁仓数量',
    unsettledOutQty: '已出库未核算',
    unsettledInQty: '已入库未核算',
    freeAvailableQty: '仓内自由库存',
  };
  for (const [key, expectedZh] of Object.entries(expectedFields)) {
    assert.equal(FIELD_ZH[key], expectedZh, `FIELD_ZH.${key} must equal ${expectedZh}`);
    assert.equal(formatFieldLabel(key), expectedZh, `formatFieldLabel(${key}) must equal ${expectedZh}`);
    assert.equal(formatResultMetricLabel(key), expectedZh, `formatResultMetricLabel(${key}) must equal ${expectedZh}`);
  }

  const invSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js'),
    'utf8',
  );
  const tradeSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/trade_forms.js'),
    'utf8',
  );
  const wbCssSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/css/workbench.css'),
    'utf8',
  );
  const v2CssSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css'),
    'utf8',
  );

  // Zero CR-007 forbidden floating drawer / orb regressions in new & touched CR-008 files
  for (const [name, src] of [
    ['hardware_inventory.js', invSrc],
    ['trade_forms.js', tradeSrc],
    ['workbench.css', wbCssSrc],
    ['erp_v2_theme.css', v2CssSrc],
  ]) {
    for (const forbidden of ['hw-copilot-drawer', 'hw-copilot-orb', 'FloatingDrawerView', 'FloatingOrb', '悬浮对话抽屉']) {
      assert.equal(src.includes(forbidden), false, `${name} must not reintroduce forbidden token: ${forbidden}`);
    }
  }

  assert.ok(wbCssSrc.includes('.hw-inv-table') && wbCssSrc.includes('table-layout: fixed;'), 'workbench.css must style .hw-inv-table with table-layout: fixed');
  assert.ok(v2CssSrc.includes('.hw-inv-table') && v2CssSrc.includes('.hw-so-reserve-panel'), 'erp_v2_theme.css must theme .hw-inv-table and .hw-so-reserve-panel');
});

test('CR-009 · 企业四岗位中文标签映射、优先排序、职责副标题与库存三态权限提示契约', async () => {
  const { ROLE_LABELS, formatRoleName } = await loadZhLabels();
  const HAS_CHINESE = /[\u4e00-\u9fff]/;
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;

  // 1. Both roleCode and canonical Chinese role keys map to pure Chinese labels in zhLabels.ts
  const enterpriseRolePairs = [
    ['enterprise_director', '企业主管'],
    ['enterprise_finance_purchase', '财务与采购负责人'],
    ['enterprise_warehouse', '仓库负责人'],
    ['enterprise_clerk', '业务员'],
  ];
  for (const [code, zhName] of enterpriseRolePairs) {
    assert.equal(ROLE_LABELS[code], zhName, `ROLE_LABELS.${code} must equal ${zhName}`);
    assert.equal(ROLE_LABELS[zhName], zhName, `ROLE_LABELS.${zhName} must equal ${zhName}`);
    assert.equal(formatRoleName(code), zhName, `formatRoleName(${code}) must equal ${zhName}`);
    assert.equal(formatRoleName(zhName), zhName, `formatRoleName(${zhName}) must equal ${zhName}`);
    assert.ok(HAS_CHINESE.test(zhName));
    assert.equal(HAS_ASCII_ENGLISH.test(zhName), false, `Enterprise role label leaked English: ${zhName}`);
  }

  // 2. AgentPermissionsPanel.tsx puts the 4 enterprise roles first in CANONICAL_ROLE_ORDER followed by legacy 7 roles
  const panelSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentPermissionsPanel.tsx'),
    'utf8',
  );
  const orderMatch = panelSrc.match(/const CANONICAL_ROLE_ORDER = \[([\s\S]*?)\];/);
  assert.ok(orderMatch, 'AgentPermissionsPanel.tsx must define CANONICAL_ROLE_ORDER');
  const orderedRoles = Array.from(orderMatch[1].matchAll(/"([^"]+)"/g), m => m[1]);
  assert.deepEqual(
    orderedRoles,
    [
      'enterprise_director',
      'enterprise_finance_purchase',
      'enterprise_warehouse',
      'enterprise_clerk',
      'sales_clerk',
      'sales_manager',
      'purchase_clerk',
      'purchase_manager',
      'warehouse_clerk',
      'director',
      'system_manager',
    ],
    'CANONICAL_ROLE_ORDER must place the 4 enterprise roles first followed by the 7 legacy roles',
  );

  // 3. Enterprise role responsibility subtitles are present, pure Chinese, and CR-006 connector tab remains intact
  const subtitleMatch = panelSrc.match(/const ENTERPRISE_ROLE_SUBTITLES[\s\S]*?=\s*\{([\s\S]*?)\};/);
  assert.ok(subtitleMatch, 'AgentPermissionsPanel.tsx must define ENTERPRISE_ROLE_SUBTITLES');
  for (const [code, zhName] of enterpriseRolePairs) {
    assert.ok(subtitleMatch[1].includes(code), `ENTERPRISE_ROLE_SUBTITLES must include ${code}`);
    assert.ok(subtitleMatch[1].includes(zhName), `ENTERPRISE_ROLE_SUBTITLES must include ${zhName}`);
  }
  for (const [, val] of subtitleMatch[1].matchAll(/:\s*"([^"]+)"/g)) {
    assert.ok(HAS_CHINESE.test(val), `Role subtitle must contain Chinese: ${val}`);
    assert.equal(HAS_ASCII_ENGLISH.test(val), false, `Role subtitle must not leak English: ${val}`);
  }
  assert.ok(panelSrc.includes('外部智能体连接器'), 'CR-006 external connector tab must remain intact');

  // 4. hardware_inventory.js covers all three stock_edit_role_mode states with exact Chinese labels
  const invSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js'),
    'utf8',
  );
  for (const token of [
    'director_direct',
    'warehouse_manager',
    'readonly',
    '主管免审直改库存',
    '仓库负责人 · 可管理库存',
    '当前岗位仅查看库存',
  ]) {
    assert.ok(invSrc.includes(token), `hardware_inventory.js must include ${token}`);
  }
});

test('CR-010 · 库存台账保留下载、查询与分档售价，精简导航与新增商品表单', () => {
  const base = path.join(ROOT, 'apps/erpnext_zh/erpnext_zh');
  const catalog = JSON.parse(fs.readFileSync(path.join(base, 'workbench_catalog.json'), 'utf8'));
  const ids = group => catalog.find(g => g.id === group).items.map(item => item.id);
  assert.equal(ids('stock')[0], 'hardware-inventory');
  assert.ok(!ids('stock').includes('product-inventory'));
  assert.ok(!ids('master').includes('item-group'));
  const src = fs.readFileSync(path.join(base, 'hardware_workbench/page/hardware_inventory/hardware_inventory.js'), 'utf8');
  assert.match(src, /product_inventory\.product_inventory\.download_inventory/);
  for (const key of ['company', 'warehouse', 'keyword', 'include_zero', 'include_disabled', 'page', 'page_size']) {
    assert.ok(src.includes(`this.state.filters.${key}`), key);
  }
  const add = src.slice(src.indexOf('openAddItemDialog() {'), src.indexOf('openCreateWarehouseDialog() {'));
  assert.doesNotMatch(add, /item_group|商品分类|Item Group/);
  for (const field of ['warehouse', 'impa_code', 'item_name', 'short_name', 'english_name', 'specification',
                       'model', 'brand', 'qty', 'uom_html', 'tax_inclusive_rate', 'prices_html']) {
    assert.ok(add.includes(`fieldname: "${field}"`), field);
  }
  const css = fs.readFileSync(path.join(base, 'public/css/workbench.css'), 'utf8');
  assert.match(css, /\.hw-inv-btn-locked:disabled\s*\{[^}]*cursor:\s*not-allowed/);
});

test('CR-011 · 基础信息角色与用户默认净化筛选及智能助手权限页聚焦企业四岗位与系统管理员', () => {
  const base = path.join(ROOT, 'apps/erpnext_zh/erpnext_zh');
  const catalog = JSON.parse(fs.readFileSync(path.join(base, 'workbench_catalog.json'), 'utf8'));
  const settingsItems = catalog.find(g => g.id === 'settings').items;
  const roleItem = settingsItems.find(item => item.id === 'role');
  const userItem = settingsItems.find(item => item.id === 'user');
  assert.deepEqual(roleItem.filters, { is_custom: 1 });
  assert.deepEqual(userItem.filters, { enabled: 1, user_type: 'System User' });

  const listJs = fs.readFileSync(path.join(base, 'public/js/workbench_list.js'), 'utf8');
  assert.ok(listJs.includes('"User"') && listJs.includes('"Role"'));

  const panelSrc = fs.readFileSync(
    path.join(ROOT, 'agent_web/src/components/agent/AgentPermissionsPanel.tsx'),
    'utf8',
  );
  assert.ok(panelSrc.includes('ACTIVE_ENTERPRISE_ROLE_CODES'));
  assert.ok(panelSrc.includes('isActiveEnterpriseRole'));
});

test('CR-012 · 采销发票合并红字冲账入口且保留采购退货与销售退货实物入口', () => {
  const catalog = JSON.parse(
    fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/workbench_catalog.json'), 'utf8'),
  );
  const purchaseIds = catalog.find(g => g.id === 'purchase').items.map(i => i.id);
  const salesIds = catalog.find(g => g.id === 'sales').items.map(i => i.id);
  assert.ok(!purchaseIds.includes('purchase-credit'));
  assert.ok(!salesIds.includes('sales-credit'));
  assert.ok(purchaseIds.includes('purchase-return') && salesIds.includes('sales-return'));
  assert.deepEqual(catalog.find(g => g.id === 'purchase').items.find(i => i.id === 'purchase-invoice').filters, {});
  assert.deepEqual(catalog.find(g => g.id === 'sales').items.find(i => i.id === 'sales-invoice').filters, {});
});

test('v2.2 · V22-REQ-02 锁仓归属与缺口核算纯中文标签映射（zhLabels + timelineModel 零英文裸露）', async () => {
  const {
    FIELD_ZH,
    RESULT_METRIC_ZH,
    formatFieldLabel,
    formatResultMetricLabel,
    formatAgentToolStatus,
    formatRecommendationLabel,
    formatAiAnalysisStatus,
  } = await loadZhLabels();
  const {
    RESULT_FIELD_ZH,
    formatResultFieldZh,
    formatToolStatusZh,
    formatRecommendationZh,
  } = await loadTimelineModel();
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;

  const expectedLabels = {
    salesOrderLineId: '原订单行',
    ownLockedQty: '本单已锁仓',
    unreservedDemandQty: '未锁仓需求',
    freeAvailableQty: '仓内自由库存',
    remainingFreeAfterFill: '分配后剩余自由库存',
  };

  for (const [key, expectedZh] of Object.entries(expectedLabels)) {
    assert.equal(FIELD_ZH[key], expectedZh, `zhLabels FIELD_ZH.${key} must equal ${expectedZh}`);
    assert.equal(RESULT_METRIC_ZH[key], expectedZh, `zhLabels RESULT_METRIC_ZH.${key} must equal ${expectedZh}`);
    assert.equal(formatFieldLabel(key), expectedZh);
    assert.equal(formatResultMetricLabel(key), expectedZh);
    assert.equal(RESULT_FIELD_ZH[key], expectedZh, `timelineModel RESULT_FIELD_ZH.${key} must equal ${expectedZh}`);
    assert.equal(formatResultFieldZh(key), expectedZh);
    assert.equal(HAS_ASCII_ENGLISH.test(expectedZh), false);
  }

  for (const code of ['PENDING_VERIFICATION', 'pending_verification']) {
    assert.equal(formatAgentToolStatus(code), '待人工核实');
    assert.equal(formatRecommendationLabel(code), '待人工核实');
    assert.equal(formatAiAnalysisStatus(code), '待人工核实');
    assert.equal(formatToolStatusZh(code), '待人工核实');
    assert.equal(formatRecommendationZh(code), '待人工核实');
  }
});

test('v2.2 · V22-REQ-03 草稿保存与 AI 风险分析解耦展示、缺失毛利率显示待核实及 PENDING_VERIFICATION 严禁绿标', () => {
  const apiSrc = fs.readFileSync(path.join(ROOT, 'agent_web/src/types/api.ts'), 'utf8');
  assert.ok(apiSrc.includes('export interface DraftSaveResult'), 'api.ts must define DraftSaveResult');
  assert.ok(apiSrc.includes('export interface AiAnalysisResult'), 'api.ts must define AiAnalysisResult');
  assert.ok(apiSrc.includes('"PENDING_VERIFICATION"'), 'ApprovalAdvisory.recommendation must include PENDING_VERIFICATION');
  assert.ok(apiSrc.includes('estimatedMarginPct?: string | null;'), 'ApprovalAdvisory.estimatedMarginPct must allow null');
  assert.ok(apiSrc.includes('estimatedMarginPct: string | null;'), 'DecisionOption.estimatedMarginPct must allow null');
  assert.ok(apiSrc.includes('pendingVerification?: boolean;'), 'ApprovalAdvisory must include optional pendingVerification');
  assert.ok(apiSrc.includes('missingEvidence?: string[];'), 'ApprovalAdvisory must include optional missingEvidence');
  assert.ok(apiSrc.includes('draftSaveResult?: DraftSaveResult;'), 'Result types must include optional draftSaveResult');
  assert.ok(apiSrc.includes('aiAnalysisResult?: AiAnalysisResult;'), 'Result types must include optional aiAnalysisResult');

  for (const rel of [
    'agent_web/src/components/QuotationArtifactCard.tsx',
    'agent_web/src/components/OrdersWorkbenchPanel.tsx',
  ]) {
    const src = fs.readFileSync(path.join(ROOT, rel), 'utf8');
    assert.ok(src.includes('ERP 草稿保存状态'), `${rel} must display ERP draft save status section`);
    assert.ok(src.includes('AI 风险分析状态'), `${rel} must display AI risk analysis status section`);
    assert.ok(
      src.includes('ERP 草稿已保存，请勿重复创建；AI 分析暂不可用，请人工核对单据'),
      `${rel} must show explicit duplicate-creation guard when AI analysis fails`,
    );
    assert.ok(src.includes('PENDING_VERIFICATION'), `${rel} must handle PENDING_VERIFICATION`);
    assert.ok(src.includes('待核实'), `${rel} must display 待核实 when margin is null/missing`);
    assert.equal(src.includes('{activeResult.advisory.estimatedMarginPct}%'), false, `${rel} must not interpolate nullable estimatedMarginPct directly`);
    assert.equal(src.includes('{opt.estimatedMarginPct}%'), false, `${rel} must not interpolate nullable option estimatedMarginPct directly`);
  }

  // V22-REQ-01 static checks on hardware_inventory.js & workbench.css
  const invSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js'),
    'utf8',
  );
  const cssSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/css/workbench.css'),
    'utf8',
  );
  assert.ok(invSrc.includes('hardware_erp.inventory_control.adjust_inventory_stock'));
  assert.ok(invSrc.includes('expected_item_modified'));
  assert.ok(invSrc.includes('confirm_zero_stock'));
  assert.ok(invSrc.includes('STOCK_CONFLICT'));
  assert.ok(invSrc.includes('ITEM_CONFLICT'));
  assert.ok(cssSrc.includes('.hw-inv-btn-adjust'));
  assert.ok(cssSrc.includes('.hw-inv-adjust-delta'));
});

test('v2.2 Batch 2 · V22-REQ-04/05/06/07 纯中文标签契约与零悬浮球红线守卫', async () => {
  const {
    FIELD_ZH,
    RESULT_METRIC_ZH,
    DOCUMENT_STATUS_ZH,
    formatFieldLabel,
    formatResultMetricLabel,
    formatDocumentStatus,
    formatResultMetricValue,
  } = await loadZhLabels();
  const HAS_ASCII_ENGLISH = /[A-Za-z]/;

  const expectedFieldPairs = {
    pendingSoQty: '销售待发货',
    pendingPoQty: '采购在途',
    coveredDraftOutQty: '锁仓已覆盖出库草稿',
    uncoveredDraftOutQty: '未覆盖出库草稿',
    cancelled: '已撤销',
    expired: '已过期',
    isEffective: '是否有效',
    Returned: '已退回待修改',
    returned: '已退回待修改',
  };
  for (const [key, expectedZh] of Object.entries(expectedFieldPairs)) {
    assert.equal(FIELD_ZH[key], expectedZh, `FIELD_ZH.${key} must equal ${expectedZh}`);
    assert.equal(RESULT_METRIC_ZH[key], expectedZh, `RESULT_METRIC_ZH.${key} must equal ${expectedZh}`);
    assert.equal(formatFieldLabel(key), expectedZh);
    assert.equal(formatResultMetricLabel(key), expectedZh);
    assert.equal(HAS_ASCII_ENGLISH.test(expectedZh), false, `${key} label leaked English: ${expectedZh}`);
  }

  for (const [status, expectedZh] of [
    ['cancelled', '已撤销'],
    ['expired', '已过期'],
    ['Returned', '已退回待修改'],
    ['returned', '已退回待修改'],
  ]) {
    assert.equal(DOCUMENT_STATUS_ZH[status], expectedZh);
    assert.equal(formatDocumentStatus(status), expectedZh);
    assert.equal(formatResultMetricValue('status', status), expectedZh);
  }
  assert.equal(formatResultMetricValue('isEffective', true), '是');
  assert.equal(formatResultMetricValue('isEffective', false), '否');

  // Ensure CR-007 zero-floating-orb / drawer redline holds across all Batch 2 frontend files
  const batch2Files = [
    'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js',
    'apps/erpnext_zh/erpnext_zh/public/js/workbench_dashboard.js',
    'apps/erpnext_zh/erpnext_zh/public/js/workbench.js',
    'apps/erpnext_zh/erpnext_zh/public/js/workbench_form.js',
    'apps/erpnext_zh/erpnext_zh/public/js/workbench_list.js',
    'apps/erpnext_zh/erpnext_zh/public/css/workbench.css',
  ];
  for (const rel of batch2Files) {
    const src = fs.readFileSync(path.join(ROOT, rel), 'utf8');
    for (const forbidden of ['hw-copilot-drawer', 'hw-copilot-orb', 'FloatingDrawerView', 'FloatingOrb', '悬浮对话抽屉']) {
      assert.equal(src.includes(forbidden), false, `${rel} must not contain forbidden token: ${forbidden}`);
    }
  }

  // Batch 2 Slice 3 audit sync contracts (#1, #5, #6, #14, #17, #18)
  const formSrc = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/workbench_form.js'), 'utf8');
  assert.ok(
    formSrc.includes('hardware_erp.enterprise_roles.return_document_for_revision') &&
      formSrc.includes('const expectedModified = String(frm.doc?.modified || "").trim();') &&
      formSrc.includes('expected_modified: expectedModified') &&
      formSrc.includes('请先刷新单据') &&
      formSrc.includes('return new Promise(() => {})'),
    'Audit #1: workbench_form.js must lock expectedModified on dialog open, guard blank modified, and call atomic return_document_for_revision',
  );
  assert.equal(formSrc.includes('record_return_reason'), false, 'Audit #1: legacy record_return_reason must be removed');

  const invSrc = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js'),
    'utf8',
  );
  assert.ok(invSrc.includes('unsettled_out_breakdown?.uncovered_draft_out_qty'), 'Audit #6: adjust warning must use uncovered_draft_out_qty');
  assert.ok(
    invSrc.includes('has_restricted_docs') &&
      invSrc.includes('is_restricted') &&
      invSrc.includes('voucherType === "Sales Order"') &&
      invSrc.includes('data-open-dt="${esc(voucherType)}" data-open-dn="${esc(voucherNo)}"') &&
      invSrc.includes('if (voucherType !== "Sales Order" || !so) return;') &&
      invSrc.includes('部分关联单据受当前岗位权限限制，已以脱敏汇总行展示'),
    'Audit #5: inventory drilldown must route reservations by voucherType/voucherNo, block non-SO release, and render restricted anonymous rows',
  );

  const dashSrc = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/workbench_dashboard.js'), 'utf8');
  assert.equal(
    dashSrc.includes('formatMoney(displayVal, row.currency'),
    false,
    'Audit #14: dashboard drilldown must never format base-currency values with foreign row.currency',
  );
  assert.ok(dashSrc.includes('company_currency') && dashSrc.includes('currency_breakdown'), 'Audit #14: base currency & breakdown support required');
  assert.ok(
    dashSrc.includes('resolveMetricStatus') &&
      dashSrc.includes('风险预警') &&
      dashSrc.includes('hw-dash-drill-tab') &&
      dashSrc.includes('if (state.subtab) args.subtab = state.subtab;') &&
      dashSrc.includes('hw-dash-split-tabs') &&
      dashSrc.includes('hw-dash-sec-pager'),
    'Audit #17/#18: subtab switching, 3-state status differentiation, and secondary_table split/pagination required',
  );
});
