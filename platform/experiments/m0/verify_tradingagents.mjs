/** Exercise the actual TradingAgents program and JSONL APIs with an offline model transport. */
import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { resolveTradingAgentsDir } from '../../backend/engines/tradingagents_paths.mjs';

const commit = '1441337941cfca71085719daa1997cb3a4335694';
const experiment = resolve(dirname(fileURLToPath(import.meta.url)), '../../.tmp/m0-tradingagents');
const upstream = resolveTradingAgentsDir();
const version = JSON.parse(await readFile(join(upstream, 'package.json'), 'utf8')).version;
const question = 'Return the fixed offline contract fixture.';
const answer = 'Synthetic contract fixture.';
const endpoint = 'https://offline-model.invalid/v1';
const fixedTime = new Date('2024-01-02T00:00:00Z');
const terminalTypes = new Set(['turn.completed', 'turn.failed', 'turn.cancelled']);

let unexpectedNetwork = 0;
globalThis.fetch = async () => {
  unexpectedNetwork++;
  throw new Error('Unexpected global fetch in offline experiment');
};

const load = path => import(pathToFileURL(join(upstream, 'dist', path)));
const [{ createEngine }, { runHeadless, EXIT }, { parseEnvelope }, { DEFAULT_LIMITS }] = await Promise.all([
  load('engine/factory.js'), load('headless/run.js'), load('contracts/events.js'), load('contracts/limits.js'),
]);

function modelTransport(mode) {
  const calls = { count: 0, aborted: 0 };
  function chunk(choices, usage) {
    return `data: ${JSON.stringify({ id: 'fixture', object: 'chat.completion.chunk', created: 0,
      model: 'offline-fixture', choices, ...(usage ? { usage } : {}) })}\n\n`;
  }
  const choice = (delta, finish_reason = null) => ({ index: 0, delta, finish_reason });
  const textBytes = new TextEncoder();
  return {
    calls,
    async fetch(input, init) {
      assert.equal(String(input), `${endpoint}/chat/completions`);
      assert.equal(init?.method, 'POST');
      const body = JSON.parse(init.body);
      assert.equal(body.model, 'offline-fixture');
      assert.equal(body.stream, true);
      calls.count++;
      if (mode === 'fail') {
        return Response.json({ error: { message: 'Fixture rejected the request.', type: 'fixture_error' } },
          { status: 400 });
      }
      const signal = init.signal;
      assert.ok(signal instanceof AbortSignal);
      let abort;
      const stream = new ReadableStream({
        start(controller) {
          const isToolStep = mode === 'calc' && calls.count === 1;
          const delta = isToolStep ? { role: 'assistant', tool_calls: [{ index: 0, id: 'fixture-calc',
            type: 'function', function: { name: 'calc', arguments: '{"expression":"a+b","values":{"a":2,"b":3}}' } }] }
            : { role: 'assistant', content: answer };
          controller.enqueue(textBytes.encode(chunk([choice(delta)])));
          if (mode === 'stall') {
            abort = () => {
              calls.aborted++;
              controller.error(signal.reason);
            };
            signal.addEventListener('abort', abort, { once: true });
            if (signal.aborted) abort();
            return;
          }
          controller.enqueue(textBytes.encode(chunk([choice({}, isToolStep ? 'tool_calls' : 'stop')])));
          controller.enqueue(textBytes.encode(chunk([], { prompt_tokens: 12, completion_tokens: 4, total_tokens: 16 })));
          controller.enqueue(textBytes.encode('data: [DONE]\n\n'));
          controller.close();
        },
        cancel() {
          if (abort) signal.removeEventListener('abort', abort);
        },
      });
      return new Response(stream, { headers: { 'content-type': 'text/event-stream' } });
    },
  };
}

function engineWith(transport, limits = DEFAULT_LIMITS) {
  return createEngine({
    model: { provider: 'openai-compatible', baseURL: endpoint, model: 'offline-fixture', thinking: 'none',
      sampling: { thinking: {}, plain: {} } },
    version, limits, today: fixedTime, contextWindow: 65536, modelLimits: { output: 4096 },
    fetch: transport.fetch, providers: {}, catalog: { agents: [], skills: [] },
  });
}

async function consume(turn, onEvent = () => {}) {
  const events = [];
  for await (const envelope of turn.events) {
    events.push(envelope);
    onEvent(envelope);
  }
  return { events, outcome: await turn.outcome };
}

function checkTurn(result, status, expectedTerminal) {
  const { events, outcome } = result;
  assert.equal(outcome.status, status);
  assert.ok(events.length > 0);
  const first = events[0];
  for (const [index, envelope] of events.entries()) {
    const parsed = parseEnvelope(envelope);
    assert.ok(parsed.ok && parsed.value !== null, `Invalid engine envelope at ${index}`);
    assert.equal(envelope.session, first.session);
    assert.equal(envelope.turn, first.turn);
    assert.equal(envelope.seq, first.seq + index);
  }
  const terminals = events.filter(item => terminalTypes.has(item.event.type));
  assert.equal(terminals.length, 1);
  assert.equal(terminals[0].event.type, expectedTerminal);
  assert.equal(events.at(-1), terminals[0]);
}

function checkCompleted(result) {
  checkTurn(result, 'completed', 'turn.completed');
  const types = result.events.map(item => item.event.type);
  assert.ok(types.indexOf('turn.started') >= 0);
  assert.ok(types.indexOf('model.text.delta') > types.indexOf('turn.started'));
  assert.ok(types.indexOf('model.step.completed') > types.indexOf('model.text.delta'));
  assert.equal(result.outcome.answer, answer);
  assert.equal(result.outcome.usage.inputTokens, 12);
  assert.equal(result.outcome.usage.outputTokens, 4);
}

function jsonlOutput(events, onEvent = () => {}) {
  return { write(line, done) {
    const envelope = JSON.parse(line);
    events.push(envelope);
    done(onEvent(envelope));
  } };
}

async function headless(engine, signal, onEvent) {
  const events = [];
  const result = await runHeadless(engine, question, { format: 'jsonl', signal,
    out: jsonlOutput(events, onEvent), err: { write(_line, done) { done(); } } });
  return { events, ...result };
}

const watchdog = setTimeout(() => {
  console.error('Offline engine contract exceeded 25 seconds');
  process.exit(1);
}, 25000);

try {
  const successTransport = modelTransport('success');
  const successEngine = engineWith(successTransport);
  const success = await consume(successEngine.ask(question));
  const next = await consume(successEngine.ask(question));
  checkCompleted(success);
  checkCompleted(next);
  assert.equal(successTransport.calls.count, 2);
  assert.equal(next.events[0].session, success.events[0].session);
  assert.notEqual(next.events[0].turn, success.events[0].turn);
  assert.equal(next.events[0].seq, success.events.at(-1).seq + 1);

  const stalled = modelTransport('stall');
  const stalledEngine = engineWith(stalled);
  const turn = stalledEngine.ask(question);
  const cancelled = await consume(turn, envelope => {
    if (envelope.event.type === 'model.text.delta') {
      turn.cancel();
      turn.cancel();
    }
  });
  checkTurn(cancelled, 'cancelled', 'turn.cancelled');
  assert.equal(stalled.calls.count, 1);
  assert.equal(stalled.calls.aborted, 1);
  assert.equal(stalledEngine.state().history.length, 0);

  const alreadyCancelled = new AbortController();
  alreadyCancelled.abort();
  const unused = modelTransport('success');
  const preAborted = await consume(engineWith(unused).ask(question, { signal: alreadyCancelled.signal }));
  checkTurn(preAborted, 'cancelled', 'turn.cancelled');
  assert.equal(unused.calls.count, 0);

  const failureTransport = modelTransport('fail');
  const failed = await consume(engineWith(failureTransport).ask(question));
  checkTurn(failed, 'failed', 'turn.failed');
  assert.equal(failureTransport.calls.count, 1);

  const calcTransport = modelTransport('calc');
  const calc = await consume(engineWith(calcTransport).ask(question));
  checkTurn(calc, 'completed', 'turn.completed');
  const toolCalls = calc.events.filter(item => item.event.type === 'tool.called');
  const toolResults = calc.events.filter(item => item.event.type === 'tool.completed');
  assert.equal(toolCalls.length, 1);
  assert.equal(toolResults.length, 1);
  assert.equal(toolCalls[0].event.name, 'calc');
  assert.equal(toolCalls[0].event.call, toolResults[0].event.call);
  assert.ok(toolCalls[0].seq < toolResults[0].seq);
  assert.equal(toolResults[0].event.summary, '5');
  assert.equal(calcTransport.calls.count, 2);
  assert.equal(calc.outcome.usage.inputTokens, 24);
  assert.equal(calc.outcome.usage.outputTokens, 8);

  const headlessTransport = modelTransport('success');
  const jsonl = await headless(engineWith(headlessTransport));
  checkCompleted(jsonl);
  assert.equal(jsonl.code, EXIT.completed);
  assert.equal(headlessTransport.calls.count, 1);

  const cappedTransport = modelTransport('calc');
  const capped = await headless(engineWith(cappedTransport, { ...DEFAULT_LIMITS, question: { steps: 1 } }));
  checkTurn(capped, 'capped', 'turn.completed');
  assert.equal(capped.outcome.cap, 'steps');
  assert.equal(capped.code, EXIT.capped);
  assert.ok(capped.events.some(item => item.event.type === 'agent.capped'));
  assert.equal(cappedTransport.calls.count, 2);

  const abortTransport = modelTransport('stall');
  const abort = new AbortController();
  const jsonlAborted = await headless(engineWith(abortTransport), abort.signal, envelope => {
    if (envelope.event.type === 'model.text.delta') abort.abort();
  });
  checkTurn(jsonlAborted, 'cancelled', 'turn.cancelled');
  assert.equal(jsonlAborted.code, EXIT.cancelled);
  assert.equal(abortTransport.calls.aborted, 1);

  const pipeTransport = modelTransport('stall');
  const broken = await headless(engineWith(pipeTransport), undefined, envelope => {
    if (envelope.event.type === 'model.text.delta') return new Error('Offline output sink closed');
  });
  assert.equal(broken.code, EXIT.failed);
  assert.equal(broken.outcome.status, 'cancelled');
  assert.equal(pipeTransport.calls.aborted, 1);
  assert.ok(broken.events.every(item => !terminalTypes.has(item.event.type)));
  assert.equal(unexpectedNetwork, 0);

  const cases = { success, next, cancelled, preAborted, failed, calc, jsonl, capped, jsonlAborted, broken };
  const events = Object.fromEntries(Object.entries(cases).map(([name, item]) => [name, item.events]));
  const outcomes = Object.fromEntries(Object.entries(cases).map(([name, item]) => [name, {
    status: item.outcome.status, events: item.events.length,
    ...(item.code === undefined ? {} : { exitCode: item.code }),
  }]));
  const hash = bytes => createHash('sha256').update(bytes).digest('hex');
  const destination = join(experiment, 'runs', randomUUID());
  await mkdir(destination, { recursive: true });
  const artifact = JSON.stringify(events, null, 2);
  await writeFile(join(destination, 'events.json'), artifact, { flag: 'wx' });
  const report = { status: 'passed', engine: 'TradingAgents', commit, version, node: process.version,
    model: 'synthetic_transport_fixture', realEngine: true, globalFetchAttempts: unexpectedNetwork,
    packageLockSha256: hash(await readFile(join(upstream, 'package-lock.json'))),
    adapterSha256: hash(await readFile(fileURLToPath(import.meta.url))),
    artifact: { filename: 'events.json', sha256: hash(artifact) },
    cases: outcomes };
  await writeFile(join(destination, 'verification.json'), JSON.stringify(report, null, 2), { flag: 'wx' });
  console.log(JSON.stringify({ ...report, destination }, null, 2));
} finally {
  clearTimeout(watchdog);
}
