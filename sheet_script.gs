// Paste into the sheet: Extensions > Apps Script, then deploy as a web app.
// Adds name to column A, site price to C, expected price to D and the date to F, on a new row.
function doPost(e) {
  var lock = LockService.getScriptLock();
  lock.waitLock(15000);
  try {
    var item = JSON.parse(e.postData.contents);
    if (!item.name || typeof item.site !== 'number' || typeof item.expected !== 'number') {
      return reply({ok: false});
    }
    var sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];

    // Find the last row that has anything in A, C or D, and write below it.
    var values = sheet.getRange(1, 1, sheet.getMaxRows(), 4).getValues();
    var last = values.length;
    while (last > 0 && values[last - 1][0] === '' && values[last - 1][2] === '' && values[last - 1][3] === '') {
      last--;
    }
    var row = last + 1;
    if (row > sheet.getMaxRows()) sheet.insertRowAfter(sheet.getMaxRows());

    // A name starting with = + - @ must stay text, not become a formula.
    var name = String(item.name);
    if (/^[=+\-@]/.test(name)) name = "'" + name;

    sheet.getRange(row, 1).setValue(name);
    sheet.getRange(row, 3, 1, 2).setValues([[item.site, item.expected]]);
    if (last > 1) {  // same euro format as the row above
      sheet.getRange(row, 3, 1, 2).setNumberFormats(sheet.getRange(last, 3, 1, 2).getNumberFormats());
    }
    // Date of the trade, as sent by the app (YYYY-MM-DD).
    if (/^\d{4}-\d{2}-\d{2}$/.test(item.date)) {
      sheet.getRange(row, 6).setValue(item.date).setNumberFormat('dd.mm.yyyy');
    }
    SpreadsheetApp.flush();
    return reply({ok: true, row: row});
  } finally {
    lock.releaseLock();
  }
}

function reply(body) {
  return ContentService.createTextOutput(JSON.stringify(body)).setMimeType(ContentService.MimeType.JSON);
}
