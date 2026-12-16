/* Single-project synthetic inbox bridge. All environment values live in Script Properties. */

function triageConfig_() {
  var p = PropertiesService.getScriptProperties().getProperties();
  if (p.SYNTHETIC_DATA_ACK !== "true" || !p.SYNTHETIC_SENDER || !p.SPREADSHEET_ID ||
      !/^[A-Za-z0-9.+_-]+@[A-Za-z0-9.-]+$/.test(p.GMAIL_ACCOUNT || "") ||
      !p.GMAIL_LABEL || !p.API_AUTH_TOKEN || p.API_AUTH_TOKEN.length < 32 ||
      !/^https:\/\/[^/?#@]+(?::\d+)?$/.test(p.API_BASE_URL || "") ||
      !/^[A-Za-z0-9_/-]+$/.test(p.GMAIL_LABEL) ||
      !/^[A-Za-z0-9.+_-]+@[A-Za-z0-9.-]+$/.test(p.SYNTHETIC_SENDER)) {
    throw new Error("invalid_private_configuration");
  }
  // The effective Gmail identity is the trigger creator's account. Never embed it in source.
  var actual = Gmail.Users.getProfile("me").emailAddress;
  if (!actual || actual.toLowerCase() !== p.GMAIL_ACCOUNT.toLowerCase()) {
    throw new Error("google_account_mismatch");
  }
  return p;
}

function apiCall_(config, method, path, payload) {
  try {
    var options = {
      method: method, contentType: "application/json", followRedirects: false,
      validateHttpsCertificates: true, muteHttpExceptions: true,
      headers: { Authorization: "Bearer " + config.API_AUTH_TOKEN }
    };
    if (payload) { options.payload = JSON.stringify(payload); }
    var response = UrlFetchApp.fetch(config.API_BASE_URL + path, options);
    return TriageCore.parseResponse(response.getResponseCode(), response.getContentText());
  } catch (_) {
    return { kind: "retry" }; // Never log the raw exception, URL, headers, or body.
  }
}

function sheetStorage_(sheet) {
  return {
    find: function (id) {
      var count = sheet.getLastRow() - 1;
      if (count <= 0) { return null; }
      var values = sheet.getRange(2, 1, count, TriageCore.HEADERS.length).getValues();
      var matches = [];
      values.forEach(function (value, index) {
        if (String(value[0]) === id) { matches.push({ row: index + 2, revision: Number(value[14]), memo: value[16] }); }
      });
      if (matches.length > 1) { throw new Error("duplicate_sheet_id"); }
      return matches.length ? matches[0] : null;
    },
    write: function (id, values, previous) {
      var row = previous ? previous.row : sheet.getLastRow() + 1;
      sheet.getRange(row, 1, 1, TriageCore.HEADERS.length).setValues([values]);
      sheet.getRange(row, 1, 1, TriageCore.HEADERS.length - 1)
        .setBackground(values[8] ? (values[3] === "高" || !values[3] ? "#fce8e6" : "#fff2cc") : "#ffffff");
      SpreadsheetApp.flush(); // Do not cache success until the write is committed.
    }
  };
}

function messageKey_(messageId) {
  return Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, messageId)
    .map(function (b) { return ("0" + ((b + 256) % 256).toString(16)).slice(-2); }).join("");
}

function findFailure_(spreadsheet, messageId) {
  var sheet = spreadsheet.getSheetByName("Failures");
  var hash = messageKey_(messageId);
  var rows = sheet.getLastRow() > 1 ? sheet.getRange(2, 1, sheet.getLastRow() - 1, 4).getValues() : [];
  var index = rows.findIndex(function (row) { return row[0] === hash; });
  return index < 0 ? null : { row: index + 2, code: rows[index][1], attempts: Number(rows[index][2]) };
}

function failure_(spreadsheet, messageId, code) {
  var sheet = spreadsheet.getSheetByName("Failures");
  var previous = findFailure_(spreadsheet, messageId);
  var attempts = previous ? previous.attempts + 1 : 1;
  if (code === "retry_pending" && attempts >= 8) { code = "retry_exhausted"; }
  var row = previous ? previous.row : sheet.getLastRow() + 1;
  // Fixed codes only. No subject, body, sender, raw API errors, or Gmail IDs.
  sheet.getRange(row, 1, 1, 4).setValues([[messageKey_(messageId), code, attempts, new Date().toISOString()]]);
}

function messagePayload_(message, config) {
  var headers = {};
  (message.payload.headers || []).forEach(function (header) {
    headers[header.name.toLowerCase()] = header.value;
  });
  var from = (headers.from || "").match(/<([^>]+)>/);
  var sender = from ? from[1] : (headers.from || "").trim();
  var subject = headers.subject || "";
  if ((message.labelIds || []).indexOf("INBOX") < 0 ||
      (message.labelIds || []).indexOf("SENT") >= 0 ||
      sender.toLowerCase() !== config.SYNTHETIC_SENDER.toLowerCase() ||
      subject.indexOf("[TRIAGE-DEMO]") !== 0) { return null; }
  var body = TriageCore.normalizedBody(TriageCore.plainText(message.payload, function (data) {
    // Advanced Gmail returns bytes; REST-compatible fixtures may return base64url.
    var bytes = Array.isArray(data) ? data : Utilities.base64DecodeWebSafe(
      data + "=".repeat((4 - data.length % 4) % 4));
    return Utilities.newBlob(bytes).getDataAsString("UTF-8");
  }));
  if (body.indexOf("検証用の架空問い合わせです。") !== 0) { return null; }
  return {
    source: "gmail", source_message_id: message.id,
    received_at: new Date(Number(message.internalDate)).toISOString(), subject: subject, body: body
  };
}

function syncExisting_(config, sheet, properties, deadline) {
  var total = sheet.getLastRow() - 1;
  if (total <= 0) { return; }
  var cursor = Number(properties.getProperty("SYNC_CURSOR") || 0) % total;
  var storage = sheetStorage_(sheet);
  for (var i = 0; i < Math.min(total, 10) && Date.now() < deadline; i++) {
    var index = (cursor + i) % total;
    var id = String(sheet.getRange(index + 2, 1).getValue());
    if (!/^[0-9a-f-]{36}$/i.test(id)) { continue; }
    var response = apiCall_(config, "get", "/v1/inquiries/" + id);
    if (response.kind === "result") { TriageCore.upsert(storage, response.result, new Date().toISOString()); }
    properties.setProperty("SYNC_CURSOR", String((index + 1) % total));
  }
}

function processInquiries() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) { return; }
  var phase = "configuration";
  try {
    var config = triageConfig_();
    phase = "storage";
    var properties = PropertiesService.getScriptProperties();
    var spreadsheet = SpreadsheetApp.openById(config.SPREADSHEET_ID);
    var sheet = spreadsheet.getSheetByName("Inquiries");
    if (!sheet || !spreadsheet.getSheetByName("Failures")) { throw new Error("setup_required"); }
    var deadline = Date.now() + 240000;
    var query = 'in:inbox newer_than:30d label:"' + config.GMAIL_LABEL + '" from:' +
      config.SYNTHETIC_SENDER + ' subject:"[TRIAGE-DEMO]" -in:sent';
    var options = { q: query, maxResults: 10 };
    var pageToken = properties.getProperty("INGEST_PAGE_TOKEN");
    if (pageToken) { options.pageToken = pageToken; }
    var page;
    phase = "gmail_list";
    try { page = Gmail.Users.Messages.list("me", options); }
    catch (_) { properties.deleteProperty("INGEST_PAGE_TOKEN"); throw new Error("gmail_list_failed"); }
    var cache = CacheService.getScriptCache();
    var storage = sheetStorage_(sheet);
    var complete = true;
    (page.messages || []).forEach(function (entry) {
      if (Date.now() >= deadline) { complete = false; return; }
      if (cache.get("done:" + entry.id)) { return; }
      phase = "failure_lookup";
      var failure = findFailure_(spreadsheet, entry.id);
      if (failure && failure.code !== "retry_pending") { return; }
      phase = "gmail_message";
      var message = Gmail.Users.Messages.get("me", entry.id, { format: "full" });
      phase = "payload";
      var payload = messagePayload_(message, config);
      if (!payload) {
        failure_(spreadsheet, entry.id, "synthetic_gate_rejected");
        cache.put("done:" + entry.id, "1", 21600);
        return;
      }
      phase = "api_submission";
      var response = apiCall_(config, "post", "/v1/inquiries", payload);
      if (response.kind === "retry") {
        failure_(spreadsheet, entry.id, "retry_pending"); complete = false; return;
      }
      if (response.kind === "reject") {
        failure_(spreadsheet, entry.id, response.code);
        cache.put("done:" + entry.id, "1", 21600);
        return;
      }
      phase = "sheet_write";
      TriageCore.upsert(storage, response.result, new Date().toISOString());
      if (failure) { spreadsheet.getSheetByName("Failures").deleteRow(failure.row); }
      cache.put("done:" + entry.id, "1", 21600);
    });
    if (complete) {
      if (page.nextPageToken) { properties.setProperty("INGEST_PAGE_TOKEN", page.nextPageToken); }
      else { properties.deleteProperty("INGEST_PAGE_TOKEN"); }
    }
    phase = "synchronize";
    syncExisting_(config, sheet, properties, deadline);
  } catch (_) {
    console.error("triage_run_failed:" + phase); // Fixed phases only; never log raw exceptions.
  } finally { lock.releaseLock(); }
}

function setupTriage() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) { return; }
  try {
    var config = triageConfig_();
    var spreadsheet = SpreadsheetApp.openById(config.SPREADSHEET_ID);
    [ ["Inquiries", TriageCore.HEADERS], ["Failures", ["message_hash", "code", "attempts", "last_seen_at"]] ]
      .forEach(function (definition) {
        var sheet = spreadsheet.getSheetByName(definition[0]) || spreadsheet.insertSheet(definition[0]);
        if (sheet.getLastRow() === 0) { sheet.appendRow(definition[1]); }
        if (JSON.stringify(sheet.getRange(1, 1, 1, definition[1].length).getValues()[0]) !==
            JSON.stringify(definition[1])) { throw new Error("unexpected_sheet_headers"); }
        sheet.setFrozenRows(1);
        var existing = sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET)
          .filter(function (item) { return item.getDescription() === "API-managed triage columns"; });
        var protection = existing.length ? existing[0] : sheet.protect().setDescription("API-managed triage columns");
        protection.setUnprotectedRanges(definition[0] === "Inquiries" ? [sheet.getRange("Q:Q")] : []);
        protection.removeEditors(protection.getEditors());
        if (protection.canDomainEdit()) { protection.setDomainEdit(false); }
      });
  } catch (_) { throw new Error("triage_setup_failed"); }
  finally { lock.releaseLock(); }
}

function installTriageTrigger() {
  triageConfig_();
  var exists = ScriptApp.getProjectTriggers().some(function (trigger) {
    return trigger.getHandlerFunction() === "processInquiries";
  });
  if (!exists) { ScriptApp.newTrigger("processInquiries").timeBased().everyMinutes(5).create(); }
}
