// Exercise the pinned native scheduler with model/provider execution replaced at its boundary.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { t as CronService } from '/usr/local/lib/node_modules/openclaw/dist/service-BpqbhOtN.js';
import { dispatchCronDelivery } from '/usr/local/lib/node_modules/openclaw/dist/run-delivery.runtime.js';
import { setActivePluginRegistry } from '/usr/local/lib/node_modules/openclaw/dist/runtime-BVx80rDa.js';
import { t as createEmptyPluginRegistry } from '/usr/local/lib/node_modules/openclaw/dist/registry-empty-55wlVNzO.js';
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'native-cron-'));
process.env.OPENCLAW_STATE_DIR = root;

async function checkScheduledReplies() {
  // Keep the real cron dispatcher and capture what reaches each outbound adapter.
  const targets = [['slack', 'C_HOME'], ['telegram', '-1009']];
  const registry = createEmptyPluginRegistry();
  const sent = [];
  for (const [channel] of targets) {
    registry.channels.push({plugin: {
      id: channel,
      config: {
        listAccountIds: () => ['default'],
        resolveAccount: () => ({accountId: 'default', enabled: true, configured: true}),
      },
      outbound: {
        deliveryMode: 'direct',
        sendText: async ({to, text}) => {
          sent.push({channel, to, text});
          return {channel, messageId: '1', chatId: to};
        },
      },
    }});
  }
  setActivePluginRegistry(registry);

  async function dispatch(channel, to, id, text) {
    const job = {id, sessionTarget: 'isolated', delivery: {mode: 'announce', channel, to, bestEffort: true}};
    const key = `agent:main:cron:${id}`;
    const cfg = {};
    return dispatchCronDelivery({
      cfg, cfgWithAgentDefaults: cfg, deps: {}, job, agentId: 'main', agentSessionKey: key, runSessionKey: key,
      runStartedAt: Date.now(), timeoutMs: 5000,
      resolvedDelivery: {ok: true, mode: 'explicit', channel, to}, deliveryRequested: true,
      undeliveredRunStatus: 'ok',
      sourceDeliveryOutcome: {satisfiesSourceDelivery: false, verifiedMessageToolDelivery: false},
      deliveryBestEffort: true,
      deliveryPayloads: [{text}], synthesizedText: text, outputText: text, summary: text,
      isAborted: () => false, withRunSession: result => result,
    });
  }

  for (const [channel, to] of targets) {
    const before = sent.length;
    const report = await dispatch(channel, to, `${channel}-report`, 'Native result');
    assert.equal(report.delivered, true, report.deliveryError);
    assert.deepEqual(sent.slice(before), [{channel, to, text: 'Native result'}]);

    const silent = await dispatch(channel, to, `${channel}-silent`, 'NO_REPLY');
    assert.equal(silent.deliverySuppressionReason, 'silent');
    assert.equal(sent.length, before + 1, `${channel} must not receive NO_REPLY`);
  }
}

const executed = [];
const service = new CronService({
  storePath: path.join(root, 'cron/jobs.json'),
  cronEnabled: true,
  log: { info() {}, warn() {}, error() {}, debug() {} },
  listConfiguredChannels: () => ['slack'],
  defaultAgentId: 'main',
  enqueueSystemEvent() {},
  requestHeartbeatNow() {},
  runIsolatedAgentJob: async ({job}) => {
    executed.push(job);
    return {status: 'ok', summary: 'Native result', delivered: true};
  },
});
try {
  await service.start();
  const job = await service.add({
    name: 'native-webhook',
    agentId: 'main',
    schedule: {kind: 'at', at: new Date(Date.now() + 2000).toISOString()},
    sessionTarget: 'isolated',
    wakeMode: 'now',
    payload: {kind: 'agentTurn', message: 'Native result'},
    delivery: {mode: 'announce', channel: 'slack', to: 'C_HOME'},
    deleteAfterRun: true,
    enabled: true,
  });
  const deadline = Date.now() + 30000;
  while (!executed.length && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 100));
  await new Promise(resolve => setTimeout(resolve, 500));
  assert.equal(executed.length, 1);
  assert.deepEqual(executed[0].delivery, {mode: 'announce', channel: 'slack', to: 'C_HOME'});
  assert.equal((await service.list({includeDisabled: true})).some(item => item.id === job.id), false);
  assert.equal(fs.existsSync(path.join(root, 'agentbarn-messages.sqlite3')), false);
  console.log('OpenClaw native one-shot execution once, explicit destination, and no bridge passed');
  await checkScheduledReplies();
  console.log('OpenClaw scheduled reports and NO_REPLY suppression passed for Slack and Telegram');
} finally {
  service.stop();
  fs.rmSync(root, {recursive: true, force: true});
}
