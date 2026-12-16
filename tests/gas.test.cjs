const test = require('node:test');
const assert = require('node:assert/strict');
const core = require('../gas/TriageCore.js');

function result(overrides = {}) {
  return {
    id: 'd69fd326-d1ed-4c93-b3bb-08d17e0d9001', received_at: '2026-12-16T01:00:00Z',
    status: 'classified', category: '配送', urgency: '低', category_probability: 0.95,
    urgency_probability: 0.92, suggested_department: '物流・配送担当', department: '物流・配送担当',
    requires_review: false, review_reasons: [], final_category: null, final_urgency: null,
    provider: 'mock', revision: 1, ...overrides
  };
}

function storage() {
  const rows = new Map();
  let fail = false;
  return {
    rows, failNext() { fail = true; },
    find(id) { const row = rows.get(id); return row ? {revision: row[14], memo: row[16]} : null; },
    write(id, row) { if (fail) { fail = false; throw new Error('simulated write failure'); } rows.set(id, row); }
  };
}

test('retries after a failed write and replays after success produce one row', () => {
  const db = storage(); db.failNext();
  assert.throws(() => core.upsert(db, result(), 'now'));
  assert.equal(db.rows.size, 0);
  core.upsert(db, result(), 'now'); core.upsert(db, result(), 'later');
  assert.equal(db.rows.size, 1);
});

test('manual note survives review synchronization and old revisions cannot overwrite it', () => {
  const db = storage(); core.upsert(db, result(), 'now');
  db.rows.get(result().id)[16] = '確認中のメモ';
  core.upsert(db, result({revision: 2, status: 'reviewed', final_urgency: '中'}), 'later');
  core.upsert(db, result(), 'stale');
  const row = db.rows.get(result().id);
  assert.equal(row[14], 2); assert.equal(row[12], '中'); assert.equal(row[16], '確認中のメモ');
});

test('all text fields and preserved notes are escaped to avoid sheet formulas', () => {
  for (const value of ['=IMPORTXML("x")', '+1', '-1', '@data', '  =1', '\tformula']) {
    assert.ok(core.textCell(value).startsWith("'"));
  }
  assert.equal(core.row(result(), 'now', '=1')[16], "'=1");
  assert.equal(core.row(result(), 'now', '')[4], 0.95);
});

test('pending and temporary failures retry, permanent errors never reflect raw response', () => {
  for (const code of [202, 429, 500, 503]) assert.equal(core.parseResponse(code, 'secret').kind, 'retry');
  assert.deepEqual(core.parseResponse(401, 'secret'), {kind: 'reject', code: 'http_401'});
  assert.equal(core.parseResponse(200, 'not JSON').code, 'invalid_api_response');
  assert.equal(core.parseResponse(200, JSON.stringify(result())).kind, 'result');
  assert.throws(() => core.upsert(storage(), {id: 'invalid'}, 'now'));
});

test('only inline text/plain is extracted; attachments and HTML are ignored', () => {
  const part = {parts: [
    {mimeType: 'text/plain', body: {data: 'plain'}},
    {mimeType: 'text/html', body: {data: 'html'}},
    {mimeType: 'text/plain', filename: 'private.txt', body: {data: 'attachment'}}
  ]};
  assert.equal(core.plainText(part, value => value).trim(), 'plain');
});

test('quotes and common signatures are stripped without changing the current message', () => {
  assert.equal(core.normalizedBody('架空の本文\r\n> 古い本文\r\n-- signature'), '架空の本文');
});
