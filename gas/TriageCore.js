/* Pure synchronization logic. No credentials, Gmail access, or network calls. */
var TriageCore = (function () {
  "use strict";
  var HEADERS = [
    "問い合わせUUID", "受信日時", "カテゴリ候補", "緊急度候補", "カテゴリ確率", "緊急度確率",
    "部署候補", "担当部署", "要確認", "確認理由", "状態", "確定カテゴリ", "確定緊急度",
    "provider", "revision", "最終同期時刻", "メモ"
  ];

  function textCell(value) {
    var text = value === null || value === undefined ? "" : String(value);
    return /^[\s]*[=+\-@]/.test(text) || /^[\t\r]/.test(text) ? "'" + text : text;
  }

  function validResult(result) {
    return result && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(result.id) &&
      ["classified", "review_required", "reviewed"].indexOf(result.status) !== -1 &&
      ["mock", "jev", "unavailable"].indexOf(result.provider) !== -1 &&
      typeof result.requires_review === "boolean" && Array.isArray(result.review_reasons) &&
      Number.isInteger(result.revision) && result.revision >= 1;
  }

  function parseResponse(status, body) {
    if (status === 202 || status === 503 || status === 429 || status >= 500) {
      return { kind: "retry" };
    }
    if (status !== 200 && status !== 201) {
      return { kind: "reject", code: "http_" + status };
    }
    try {
      var result = JSON.parse(body);
      return validResult(result) ? { kind: "result", result: result } :
        { kind: "reject", code: "invalid_api_response" };
    } catch (_) {
      return { kind: "reject", code: "invalid_api_response" };
    }
  }

  function row(result, syncedAt, memo) {
    return [
      result.id, result.received_at, result.category, result.urgency,
      result.category_probability, result.urgency_probability, result.suggested_department,
      result.department, result.requires_review, result.review_reasons.join(", "), result.status,
      result.final_category, result.final_urgency, result.provider, result.revision, syncedAt, memo || ""
    ].map(function (value) {
      return typeof value === "number" || typeof value === "boolean" ? value : textCell(value);
    });
  }

  // The storage adapter owns the ID lookup and row write. Calling twice updates the same ID.
  function upsert(storage, result, syncedAt) {
    if (!validResult(result)) { throw new Error("invalid_api_response"); }
    var previous = storage.find(result.id);
    if (previous && previous.revision > result.revision) { return; }
    storage.write(result.id, row(result, syncedAt, previous ? previous.memo : ""), previous);
  }

  function plainText(part, decode) {
    if (!part || part.filename) { return ""; }
    if (part.mimeType === "text/plain" && part.body && part.body.data) {
      return decode(part.body.data);
    }
    return (part.parts || []).map(function (child) { return plainText(child, decode); }).join("\n");
  }

  function normalizedBody(text) {
    // This is not a complete personal-data scrubber. Only synthetic inboxes are permitted.
    return text.replace(/\r\n?/g, "\n").split(/\n-- |\nOn .+wrote:|\n-----Original Message-----/)[0]
      .split("\n").filter(function (line) { return !/^>/.test(line); }).join("\n").trim();
  }

  return {
    HEADERS: HEADERS, textCell: textCell, parseResponse: parseResponse, row: row,
    upsert: upsert, plainText: plainText, normalizedBody: normalizedBody
  };
})();
if (typeof module !== "undefined") { module.exports = TriageCore; }
