/**
 * Newt usage logging: receives batches of events from Newt (src/newt/usage.py) and adds them
 * to the Sheet this script is bound to. Every row goes to two tabs:
 *   All usage    every event, from everyone
 *   <NetID>      that student's events (guest sittings go to "guest"). A NetID has no
 *                spaces, so no student's tab can clash with "All usage"
 *
 * Set up (once, in the instructor's UW Google account; see docs/usage-tracking.md):
 *   1. Open the Sheet → Extensions → Apps Script. Paste this file in place of Code.gs. Save.
 *   2. Project Settings (gear) → Script Properties → add USAGE_KEY = a long random string.
 *   3. Deploy → New deployment → type "Web app". Execute as: Me. Who has access: Anyone.
 *      (Newt can't sign in to Google; the key is what keeps strangers out.)
 *   4. Copy the web app URL. Newt is given the URL and key (usage_endpoint, or the
 *      NEWT_USAGE_ENDPOINT repository secret for releases).
 * Newt's Student Usage window reads the rows back with the same key ({"action": "read"}).
 * After editing this script: Deploy → Manage deployments → edit → Version: New version,
 * so the same URL runs the new code.
 */

var COLUMNS = ['t', 'student', 'session', 'computer', 'version', 'event', 'item', 'detail'];
var ALL = 'All usage';

function doPost(e) {
  var body;
  try {
    body = JSON.parse(e.postData.contents);
  } catch (err) {
    return answer({ ok: false, error: 'not JSON' });
  }
  var key = PropertiesService.getScriptProperties().getProperty('USAGE_KEY');
  if (!key || body.key !== key) return answer({ ok: false, error: 'key' });
  if (body.action === 'read') return read();
  var rows = body.rows || [];
  if (!rows.length) return answer({ ok: true, added: 0 });

  var byStudent = {};
  var all = rows.map(function (r) {
    var row = COLUMNS.map(function (c) {
      var v = r[c];
      if (c === 'detail') return JSON.stringify(v || {});
      return v === undefined || v === null ? '' : String(v);
    });
    var who = studentTab(r.student);
    (byStudent[who] = byStudent[who] || []).push(row);
    return row;
  });

  var lock = LockService.getScriptLock();       // two computers sending at once don't overwrite each other
  lock.waitLock(30000);
  try {
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    append(tab(ss, ALL), all);
    Object.keys(byStudent).forEach(function (w) { append(tab(ss, w), byStudent[w]); });
  } finally {
    lock.releaseLock();
  }
  return answer({ ok: true, added: rows.length });
}

function doGet() {                                // opening the URL in a browser: it's alive
  return answer({ ok: true, newt: 'usage' });
}

/** A student's tab name: their NetID, tidied so nothing odd can become a tab name. */
function studentTab(student) {
  var s = String(student || 'guest').toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 30);
  return s || 'guest';
}

/** The tab, made with its header row (frozen) the first time. */
function tab(ss, name) {
  var sh = ss.getSheetByName(name);
  if (!sh) {
    sh = name === ALL ? ss.insertSheet(name, 0) : ss.insertSheet(name, ss.getNumSheets());
    sh.getRange(1, 1, 1, COLUMNS.length).setValues([COLUMNS]).setFontWeight('bold');
    sh.setFrozenRows(1);
  }
  return sh;
}

function append(sh, rows) {
  var range = sh.getRange(sh.getLastRow() + 1, 1, rows.length, COLUMNS.length);
  range.setNumberFormat('@');                    // plain text: no time, ID or version turned into a number
  range.setValues(rows);
}

/** Newt's Student Usage window (the instructor's, with the key): every row of All usage. */
function read() {
  var sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(ALL);
  if (!sh || sh.getLastRow() < 2) return answer({ ok: true, columns: COLUMNS, rows: [] });
  var values = sh.getRange(2, 1, sh.getLastRow() - 1, COLUMNS.length).getValues();
  var rows = values.map(function (r) {
    return r.map(function (v) { return v instanceof Date ? v.toISOString().slice(0, 19) + 'Z' : String(v); });
  });
  return answer({ ok: true, columns: COLUMNS, rows: rows });
}

function answer(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
