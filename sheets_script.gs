/**
 * Приёмник заявок бота «Ольга · живые встречи».
 *
 * 1. Откройте Google Таблицу → Расширения → Apps Script.
 * 2. Вставьте этот код, замените TOKEN на свою длинную строку.
 * 3. Развернуть → Новое развёртывание → Веб-приложение.
 *    Запуск от имени: Я. Доступ: Все.
 * 4. Скопируйте URL (оканчивается на /exec) и токен — они нужны в переменных
 *    SHEETS_URL и SHEETS_TOKEN.
 */

const TOKEN = 'замените-на-свой-секрет';
const SHEET_NAME = 'Заявки';
const HEADERS = [
  'ID', 'Дата заявки', 'Имя', 'Телефон', 'Программа',
  'Метро', 'Дата встречи', 'Время', 'Сумма', 'Комментарий', 'Telegram', 'user_id',
];

function doPost(e) {
  try {
    const body = JSON.parse((e && e.postData && e.postData.contents) || '{}');

    if (String(body.token || '') !== TOKEN) {
      return out({ ok: false, error: 'bad token' });
    }

    const sheet = getSheet_();
    sheet.appendRow([
      body.id || '',
      body.created || '',
      body.name || '',
      body.phone || '',
      body.program || '',
      body.metro || '',
      body.date || '',
      body.time || '',
      body.price || 0,
      body.comment || '',
      body.username || '',
      body.user_id || '',
    ]);

    return out({ ok: true, row: sheet.getLastRow() });
  } catch (err) {
    return out({ ok: false, error: String(err) });
  }
}

function doGet() {
  return out({ ok: true, service: 'vstrechi-bot' });
}

function getSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(SHEET_NAME);

  if (!sheet) {
    sheet = ss.insertSheet(SHEET_NAME);
  }

  if (sheet.getLastRow() === 0) {
    sheet.appendRow(HEADERS);
    sheet.getRange(1, 1, 1, HEADERS.length)
      .setFontWeight('bold')
      .setBackground('#1f3864')
      .setFontColor('#ffffff');
    sheet.setFrozenRows(1);
    sheet.setColumnWidth(1, 60);
    sheet.setColumnWidth(2, 150);
    sheet.setColumnWidth(3, 140);
    sheet.setColumnWidth(4, 140);
    sheet.setColumnWidth(5, 220);
    sheet.setColumnWidth(6, 220);
    sheet.setColumnWidth(7, 110);
    sheet.setColumnWidth(8, 70);
    sheet.setColumnWidth(9, 80);
    sheet.setColumnWidth(10, 220);
    sheet.setColumnWidth(11, 140);
    sheet.setColumnWidth(12, 100);
  }

  return sheet;
}

function out(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}
