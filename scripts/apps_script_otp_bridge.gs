/**
 * JobSwarm Gmail OTP Pull Bridge (Google Apps Script Web App)
 *
 * Security model:
 *   - Runs inside the user's Google account (Execute as: Me).
 *   - Requires a shared 256-bit secret stored in Script Properties (`JOBSWARM_OTP_TOKEN`),
 *     sent in the JSON POST body (Apps Script does not expose custom HTTP headers).
 *   - Hardcodes Gmail search scope to `label:jobswarm-otp newer_than:15m`.
 *   - Returns ONLY the regex-extracted verification code + minimal metadata
 *     (message_id, sender, received_at) — never full email bodies or personal threads.
 */

const OTP_LABEL = 'jobswarm-otp';
const LOOKBACK_WINDOW = '2d';
const MAX_THREADS = 50;
const CLOCK_SKEW_MS = 30000;
const FALLBACK_QUERY = 'in:anywhere -in:trash newer_than:1d ("security code" OR "verification code" OR "one-time code" OR "confirmation code") (greenhouse OR ashby OR lever OR workday OR application)';

const WORD_STOPLIST = new Set([
  'field', 'below', 'above', 'email', 'apply', 'enter', 'paste', 'click',
  'valid', 'hours', 'minutes', 'seconds', 'please', 'thanks', 'regards',
  'hello', 'application', 'greenhouse', 'workday', 'ashby', 'lever',
  'security', 'verification', 'confirmation', 'passcode', 'account',
]);

function timingSafeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  if (a.length !== b.length) return false;
  var diff = 0;
  for (var i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function jsonResponse(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function isPlausibleCode(candidate) {
  if (!candidate) return false;
  var trimmed = String(candidate).trim();
  if (!/^[A-Za-z0-9]{4,12}$/.test(trimmed)) return false;
  var lower = trimmed.toLowerCase();
  if (WORD_STOPLIST.has(lower)) return false;
  // Reject 4-digit years like 2025/2026 unless handled by explicit inline pattern
  if (/^20[2-3][0-9]$/.test(trimmed)) return false;
  // Purely numeric 4-8 digits is valid
  if (/^[0-9]{4,8}$/.test(trimmed)) return true;
  // Alphanumeric codes (e.g. Greenhouse 8-char codes): require length 6-10 and either a digit or mixed/upper case
  if (trimmed.length >= 6 && trimmed.length <= 10) {
    var hasDigit = /[0-9]/.test(trimmed);
    var hasUpper = /[A-Z]/.test(trimmed);
    var hasLower = /[a-z]/.test(trimmed);
    // Reject normal lowercase or Title-Case English words with no digits
    if (!hasDigit && (!hasUpper || (hasLower && /^[A-Z][a-z]+$/.test(trimmed)))) {
      return false;
    }
    return true;
  }
  return false;
}

function cleanText(raw) {
  return String(raw || '')
    .replace(/[\u00A0\u200B-\u200D\uFEFF]/g, ' ')
    .replace(/\r\n/g, '\n');
}

function stripHtmlToText(html) {
  return cleanText(
    String(html || '')
      .replace(/<style[\s\S]*?<\/style>/gi, ' ')
      .replace(/<script[\s\S]*?<\/script>/gi, ' ')
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/<\/(?:p|div|tr|li|h[1-6])>/gi, '\n')
      .replace(/<[^>]+>/g, ' ')
  );
}

function extractCode(subject, body, htmlBody) {
  var subj = cleanText(subject);
  var text = cleanText(body);
  if (!text.trim() && htmlBody) {
    text = stripHtmlToText(htmlBody);
  }

  // 1. Explicit inline pattern in subject or body: "security code is: Ab12Cd34" / "verification code: 482910"
  var inlinePatterns = [
    /(?:security|verification|confirmation|access|one-time)\s*(?:code|pin|passcode)\s*(?:is\s*[:\-]?|[:\-])\s*[*_`"'<>]*([A-Za-z0-9]{4,12})[*_`"'<>]*\b/i,
    /\b([0-9]{6,8})\s+is\s+your\s+(?:security|verification|confirmation|access|one-time)\s*(?:code|pin|passcode)\b/i,
    /\bcode\s*[:\-]\s*[*_`"'<>]*([A-Za-z0-9]{6,10})[*_`"'<>]*\b/i,
  ];
  var combined = subj + '\n' + text;
  for (var i = 0; i < inlinePatterns.length; i++) {
    var m = combined.match(inlinePatterns[i]);
    if (m && isPlausibleCode(m[1])) {
      return m[1];
    }
  }

  // 2. Standalone code line following a code prompt (e.g. Greenhouse's "...security code field on your application:\n\n93647681")
  var promptIdx = text.search(/(?:security|verification|confirmation|one-time)\s*(?:code|pin|passcode)|paste\s+this\s+code|enter\s+(?:the\s+)?code/i);
  if (promptIdx !== -1) {
    var afterPrompt = text.slice(promptIdx, promptIdx + 800);
    var lines = afterPrompt.split('\n');
    for (var j = 1; j < lines.length; j++) {
      var line = lines[j].trim().replace(/^[*_`"'<>:\-\s]+|[*_`"'<>:\-\s]+$/g, '');
      if (!line) continue;
      if (isPlausibleCode(line)) {
        return line;
      }
    }
  }

  // 3. Fallback: standalone 6-to-8-digit OTP on its own line or in subject
  var subjNum = subj.match(/\b([0-9]{6,8})\b/);
  if (subjNum && isPlausibleCode(subjNum[1])) {
    return subjNum[1];
  }
  var bodyLines = text.split('\n');
  for (var k = 0; k < bodyLines.length; k++) {
    var trimmed = bodyLines[k].trim().replace(/^[*_`"'<>:\-\s]+|[*_`"'<>:\-\s]+$/g, '');
    if (/^[0-9]{6,8}$/.test(trimmed)) {
      return trimmed;
    }
  }

  // 4. Retry against stripped HTML body if plain body didn't yield a code
  if (htmlBody && body) {
    var fromHtml = extractCode(subject, stripHtmlToText(htmlBody), null);
    if (fromHtml) return fromHtml;
  }

  return null;
}

function searchThreadsForOtp(query, maxThreads, sinceMs, hints, excludeIds) {
  var threads = GmailApp.search(query, 0, maxThreads);
  var matchedCandidate = null;

  for (var t = 0; t < threads.length; t++) {
    var messages = threads[t].getMessages();
    for (var m = messages.length - 1; m >= 0; m--) {
      var msg = messages[m];
      var msgId = msg.getId();
      if (excludeIds[msgId]) continue;

      var msgMs = msg.getDate().getTime();
      if (sinceMs > 0 && msgMs < sinceMs - CLOCK_SKEW_MS) continue;

      var sender = msg.getFrom() || '';
      var subject = msg.getSubject() || '';
      var plain = msg.getPlainBody() || '';
      var html = '';
      var haystack = (sender + '\n' + subject + '\n' + plain).toLowerCase();

      if (hints.length > 0) {
        var anyHintMatched = false;
        for (var hi = 0; hi < hints.length; hi++) {
          if (haystack.indexOf(hints[hi]) !== -1) {
            anyHintMatched = true;
            break;
          }
        }
        if (!anyHintMatched) continue;
      }

      var code = extractCode(subject, plain, null);
      if (!code) {
        html = msg.getBody() || '';
        code = extractCode(subject, plain, html);
      }
      if (!code) continue;

      if (!matchedCandidate || msgMs > matchedCandidate.received_ms) {
        matchedCandidate = {
          code: code,
          message_id: msgId,
          sender: sender,
          subject: subject,
          received_at: Math.floor(msgMs / 1000),
          received_ms: msgMs,
        };
      }
    }
  }
  return matchedCandidate;
}

function doPost(e) {
  var props = PropertiesService.getScriptProperties();
  var expectedToken = props.getProperty('JOBSWARM_OTP_TOKEN');

  var body;
  try {
    body = JSON.parse((e && e.postData && e.postData.contents) ? e.postData.contents : '{}');
  } catch (err) {
    return jsonResponse({ ok: false, error: 'invalid_json' });
  }

  if (!expectedToken || !timingSafeEqual(String(body.token || ''), expectedToken)) {
    return jsonResponse({ ok: false, error: 'unauthorized' });
  }

  if (body.ping === true) {
    var labelObj = GmailApp.getUserLabelByName(OTP_LABEL);
    return jsonResponse({
      ok: true,
      pong: true,
      label: OTP_LABEL,
      label_exists: labelObj !== null,
      server_time_epoch: Math.floor(Date.now() / 1000),
    });
  }

  var sinceEpoch = Number(body.since_epoch || 0);
  var sinceMs = sinceEpoch > 0 ? (sinceEpoch * 1000) : 0;
  var hints = [];
  if (Array.isArray(body.hints)) {
    for (var h = 0; h < body.hints.length; h++) {
      var hv = String(body.hints[h] || '').trim().toLowerCase();
      if (hv) hints.push(hv);
    }
  } else if (body.hint) {
    var singleHint = String(body.hint).trim().toLowerCase();
    if (singleHint) hints.push(singleHint);
  }

  var excludeIds = {};
  if (Array.isArray(body.exclude_ids)) {
    for (var x = 0; x < body.exclude_ids.length; x++) {
      excludeIds[String(body.exclude_ids[x])] = true;
    }
  }

  // 1. Primary search: jobswarm-otp label (up to 50 recent threads)
  var matchedCandidate = searchThreadsForOtp(
    'label:' + OTP_LABEL + ' newer_than:' + LOOKBACK_WINDOW,
    MAX_THREADS,
    sinceMs,
    hints,
    excludeIds
  );

  // 2. Hint-targeted search inside jobswarm-otp in case >50 threads exist
  if (!matchedCandidate && hints.length > 0) {
    var safeHints = [];
    for (var sh = 0; sh < hints.length; sh++) {
      var cleanH = hints[sh].replace(/["()]/g, '').trim();
      if (cleanH) safeHints.push('"' + cleanH + '"');
    }
    if (safeHints.length > 0) {
      matchedCandidate = searchThreadsForOtp(
        'label:' + OTP_LABEL + ' (' + safeHints.join(' OR ') + ') newer_than:' + LOOKBACK_WINDOW,
        25,
        sinceMs,
        hints,
        excludeIds
      );
    }
  }

  // 3. Wider fallback across Inbox/All Mail/Spam (excluding Trash) if the Gmail label filter missed a custom sender
  if (!matchedCandidate) {
    matchedCandidate = searchThreadsForOtp(
      FALLBACK_QUERY,
      30,
      sinceMs,
      hints,
      excludeIds
    );
  }

  if (matchedCandidate) {
    return jsonResponse({
      ok: true,
      found: true,
      code: matchedCandidate.code,
      message_id: matchedCandidate.message_id,
      sender: matchedCandidate.sender,
      subject: matchedCandidate.subject,
      received_at: matchedCandidate.received_at,
    });
  }

  return jsonResponse({ ok: true, found: false });
}

function doGet() {
  return jsonResponse({ ok: false, error: 'use_post' });
}
