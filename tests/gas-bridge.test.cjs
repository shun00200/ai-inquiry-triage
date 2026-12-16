const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const crypto = require('node:crypto');
const core = require('../gas/TriageCore.js');

const saved = {
  id: 'd69fd326-d1ed-4c93-b3bb-08d17e0d9001', received_at: '2026-12-16T01:00:00Z',
  status: 'classified', category: '配送', urgency: '低', category_probability: 0.95,
  urgency_probability: 0.92, suggested_department: '物流・配送担当', department: '物流・配送担当',
  requires_review: false, review_reasons: [], final_category: null, final_urgency: null,
  provider: 'mock', revision: 1
};

class Sheet {
  constructor(headers) { this.rows = [headers]; this.failNext = false; }
  getLastRow() { return this.rows.length; }
  deleteRow(index) { this.rows.splice(index - 1, 1); }
  getRange(row, col, height = 1, width = 1) {
    return {
      getValues: () => Array.from({length: height}, (_, i) =>
        Array.from({length: width}, (_, j) => this.rows[row - 1 + i]?.[col - 1 + j] ?? '')),
      getValue: () => this.rows[row - 1]?.[col - 1] ?? '',
      setValues: values => {
        if (this.failNext) { this.failNext = false; throw new Error('simulated failure'); }
        values.forEach((value, i) => {
          this.rows[row - 1 + i] ||= [];
          value.forEach((cell, j) => { this.rows[row - 1 + i][col - 1 + j] = cell; });
        });
      },
      setBackground: () => {}
    };
  }
}

function environment() {
  const properties = new Map(Object.entries({
    SYNTHETIC_DATA_ACK: 'true', SYNTHETIC_SENDER: 'synthetic@example.invalid',
    GMAIL_ACCOUNT: 'operator@example.invalid',
    SPREADSHEET_ID: 'synthetic-sheet', GMAIL_LABEL: 'AI_TRIAGE_DEMO',
    API_AUTH_TOKEN: 'synthetic-api-auth-token-for-tests-only', API_BASE_URL: 'https://example.invalid'
  }));
  const cache = new Map(); const calls = []; const logs = [];
  const sheets = {
    Inquiries: new Sheet(core.HEADERS),
    Failures: new Sheet(['message_hash', 'code', 'attempts', 'last_seen_at'])
  };
  const message = {
    id: 'synthetic-gmail-id', internalDate: '1797373200000', labelIds: ['INBOX', 'Label_demo'],
    payload: {mimeType: 'text/plain', headers: [
      {name: 'From', value: 'Synthetic <synthetic@example.invalid>'},
      {name: 'Subject', value: '[TRIAGE-DEMO] 架空の発送状況'}
    ], body: {data: Buffer.from('検証用の架空問い合わせです。発送予定を教えてください。').toString('base64url')}}
  };
  let status = 201;
  const sandbox = {
    TriageCore: core, console: {error: value => logs.push(value)},
    PropertiesService: {getScriptProperties: () => ({
      getProperties: () => Object.fromEntries(properties),
      getProperty: key => properties.get(key), setProperty: (k, v) => properties.set(k, v),
      deleteProperty: key => properties.delete(key)
    })},
    LockService: {getScriptLock: () => ({tryLock: () => true, releaseLock: () => {}})},
    SpreadsheetApp: {openById: () => ({getSheetByName: name => sheets[name]}), flush: () => {}},
    CacheService: {getScriptCache: () => ({get: key => cache.get(key), put: (k, v) => cache.set(k, v)})},
    Gmail: {Users: {getProfile: () => ({emailAddress: properties.get('GMAIL_ACCOUNT')}), Messages: {
      list: () => ({messages: [{id: message.id}], nextPageToken: 'next-page'}),
      get: () => message
    }}},
    Utilities: {
      DigestAlgorithm: {SHA_256: 'sha256'},
      computeDigest: (_, text) => Array.from(crypto.createHash('sha256').update(text).digest()),
      base64DecodeWebSafe: value => Buffer.from(value, 'base64url'),
      newBlob: bytes => ({getDataAsString: () => Buffer.from(bytes).toString('utf8')})
    },
    UrlFetchApp: {fetch: (url, options) => {
      calls.push({url, options});
      return {getResponseCode: () => status, getContentText: () => JSON.stringify(saved)};
    }}
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(require.resolve('../gas/Code.gs'), 'utf8'), sandbox);
  return {sandbox, properties, cache, calls, sheets, message, logs, setStatus(value) {status = value;}};
}

test('bridge retries a committed API result after a sheet failure without duplicate rows', () => {
  const env = environment(); env.sheets.Inquiries.failNext = true;
  env.sandbox.processInquiries();
  assert.equal(env.sheets.Inquiries.rows.length, 1);
  assert.equal(env.cache.size, 0);
  assert.equal(env.properties.has('INGEST_PAGE_TOKEN'), false);
  env.sandbox.processInquiries(); env.sandbox.processInquiries();
  assert.equal(env.sheets.Inquiries.rows.length, 2);
  assert.equal(env.sheets.Inquiries.rows[1][0], saved.id);
  assert.ok(env.calls.every(call => call.options.followRedirects === false));
  const sent = JSON.parse(env.calls.find(call => call.options.method === 'post').options.payload);
  assert.equal(sent.source_message_id, env.message.id);
  assert.ok(!('sender' in sent));
  assert.deepEqual(env.logs, ['triage_run_failed:sheet_write']);
});

test('wrong sender, sent messages, and missing synthetic marker never reach API', () => {
  for (const mutate of [
    env => {env.message.payload.headers[0].value = 'other@example.invalid';},
    env => {env.message.labelIds.push('SENT');},
    env => {env.message.payload.body.data = Buffer.from('架空ですが目印なし').toString('base64url');}
  ]) {
    const env = environment(); mutate(env); env.sandbox.processInquiries();
    assert.equal(env.calls.length, 0);
    assert.equal(env.sheets.Failures.rows[1][1], 'synthetic_gate_rejected');
  }
});

test('Advanced Gmail byte arrays decode directly without base64 decoding', () => {
  const env = environment();
  const body = '検証用の架空問い合わせです。発送予定を教えてください。';
  env.message.payload.body.data = Array.from(Buffer.from(body), byte => byte > 127 ? byte - 256 : byte);
  env.sandbox.Utilities.base64DecodeWebSafe = () => assert.fail('Already decoded bytes must not be decoded again');
  env.sandbox.processInquiries();
  const sent = JSON.parse(env.calls.find(call => call.options.method === 'post').options.payload);
  assert.equal(sent.body, body);
  assert.equal(env.sheets.Inquiries.rows.length, 2);
  assert.deepEqual(env.logs, []);
});

test('Google errors log only a fixed processing phase', () => {
  const env = environment();
  env.sandbox.Gmail.Users.Messages.get = () => { throw new Error('private-body-and-credential-must-not-be-logged'); };
  env.sandbox.processInquiries();
  assert.deepEqual(env.logs, ['triage_run_failed:gmail_message']);
  assert.equal(env.calls.length, 0);
});

test('202 is not written as completed, and eight retries require manual intervention', () => {
  const env = environment(); env.setStatus(202);
  for (let index = 0; index < 10; index++) env.sandbox.processInquiries();
  assert.equal(env.calls.length, 8);
  assert.equal(env.sheets.Inquiries.rows.length, 1);
  assert.equal(env.sheets.Failures.rows[1][1], 'retry_exhausted');
});

test('permanent HTTP errors are not resent until the failure row is removed', () => {
  const env = environment(); env.setStatus(401);
  env.sandbox.processInquiries(); env.cache.clear(); env.sandbox.processInquiries();
  assert.equal(env.calls.length, 1);
  assert.equal(env.sheets.Failures.rows[1][1], 'http_401');
});

test('configuration rejects plaintext HTTP before network access', () => {
  const env = environment(); env.properties.set('API_BASE_URL', 'http://example.invalid');
  env.sandbox.processInquiries();
  assert.equal(env.calls.length, 0); assert.deepEqual(env.logs, ['triage_run_failed:configuration']);
});

test('wrong Google account stops before mailbox, spreadsheet, or backend access', () => {
  const env = environment();
  env.sandbox.Gmail.Users.getProfile = () => ({emailAddress: 'different@example.invalid'});
  env.sandbox.Gmail.Users.Messages.list = () => assert.fail('Mailbox must not be read');
  env.sandbox.SpreadsheetApp.openById = () => assert.fail('Spreadsheet must not be opened');
  env.sandbox.processInquiries();
  assert.equal(env.calls.length, 0);
  assert.deepEqual(env.logs, ['triage_run_failed:configuration']);
  assert.throws(() => env.sandbox.setupTriage(), /triage_setup_failed/);
  assert.throws(() => env.sandbox.installTriageTrigger(), /google_account_mismatch/);
});

test('missing expected account stops before even requesting the Google identity', () => {
  const env = environment(); env.properties.delete('GMAIL_ACCOUNT');
  env.sandbox.Gmail.Users.getProfile = () => assert.fail('Invalid configuration must not call Google');
  env.sandbox.processInquiries();
  assert.equal(env.calls.length, 0);
  assert.deepEqual(env.logs, ['triage_run_failed:configuration']);
});
