"""Бот записи на живые встречи. Только кнопки, без ИИ.

Запуск: python bot.py
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F, types
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from aiohttp import ClientSession, ClientTimeout, web
from dotenv import load_dotenv

import data
import db

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("vstrechi")

BOT_TOKEN = (os.getenv("BOT_TOKEN") or "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID") or "0")
SHEETS_URL = (os.getenv("SHEETS_URL") or "").strip()
SHEETS_TOKEN = (os.getenv("SHEETS_TOKEN") or "").strip()
TZ = os.getenv("TZ", "Europe/Moscow")

bot: Bot | None = None
dp = Dispatcher()


class Form(StatesGroup):
    name = State()
    phone = State()
    comment = State()


# ---------- клавиатуры ----------
def main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Программы", callback_data="progs")],
        [InlineKeyboardButton(text="Расписание", callback_data="schedule")],
        [InlineKeyboardButton(text="Оставить заявку", callback_data="want")],
        [InlineKeyboardButton(text="Связаться", callback_data="contact")],
    ])


def programs_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=p["title"], callback_data=f"p:{slug}")]
        for slug, p in data.PROGRAMS.items()
    ]
    rows.append([InlineKeyboardButton(text="В меню", callback_data="menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def program_kb(slug: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Выбрать дату", callback_data=f"m:{slug}")],
        [InlineKeyboardButton(text="Назад", callback_data="progs")],
    ])


def metros_kb(slug: str) -> InlineKeyboardMarkup:
    numbers = {0: "1", 1: "2", 2: "3", 3: "4"}
    rows = [
        [InlineKeyboardButton(text=metro, callback_data=f"ms:{slug}:{i}")]
        for i, metro in enumerate(data.metros_for(slug))
    ]
    rows.append([InlineKeyboardButton(text="Назад", callback_data=f"p:{slug}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def dates_kb(slug: str, metro: str) -> InlineKeyboardMarkup:
    rows = []
    for s in data.slots_for_metro(slug, metro):
        label = f"{data.human_date(s['date'])} · {s['time']} · {s['metro']}"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"ds:{s['id']}")])
    rows.append([InlineKeyboardButton(text="Другое метро", callback_data=f"m:{slug}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def schedule_kb() -> InlineKeyboardMarkup:
    rows = []
    for slug, p in data.PROGRAMS.items():
        for s in data.slots_for(slug):
            label = f"{p['title']}: {data.human_date(s['date'])}, {s['time']}, {s['metro']}"
            rows.append([InlineKeyboardButton(text=label, callback_data=f"ds:{s['id']}")])
    rows.append([InlineKeyboardButton(text="В меню", callback_data="menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Подтвердить", callback_data="cf")],
        [InlineKeyboardButton(text="Отмена", callback_data="menu")],
    ])


def phone_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отправить телефон", request_contact=True)]],
        resize_keyboard=True, one_time_keyboard=True,
    )


def skip_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Пропустить", callback_data="skip_comment")],
    ])


# ---------- меню ----------
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext) -> None:
    await state.clear()

    user = message.from_user
    source = "прямая ссылка"
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].strip():
        source = parts[1].strip()[:40]

    is_new = db.touch_user(user.id, user.username or "", user.full_name or "", source)

    await message.answer(data.HELLO, reply_markup=main_kb())

    if is_new:
        await _notify_new_user(user, source)
    await _push_visit(user, source, is_new)


@dp.message(Command("help"))
async def cmd_help(message: types.Message) -> None:
    await message.answer("/start — меню\n/admin — заявки (для организатора)")


@dp.callback_query(F.data == "menu")
async def cb_menu(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.message.edit_text(data.HELLO, reply_markup=main_kb())
    await callback.answer()


@dp.callback_query(F.data == "contact")
async def cb_contact(callback: types.CallbackQuery) -> None:
    await callback.message.answer(data.CONTACT_TEXT)
    await callback.answer()


@dp.callback_query(F.data == "progs")
async def cb_progs(callback: types.CallbackQuery) -> None:
    await callback.message.edit_text(
        "Выберите программу — расскажу подробности, даты и метро:",
        reply_markup=programs_kb(),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("p:"))
async def cb_program(callback: types.CallbackQuery) -> None:
    slug = callback.data.split(":", 1)[1]
    program = data.PROGRAMS.get(slug)
    if program is None:
        await callback.answer("Не нашёл такую программу", show_alert=True)
        return

    text = (
        f"{program['title']}\n{program['subtitle']}\n\n"
        f"{program['about']}\n\n"
        f"{program['terms']}\n"
        f"{program['price_text']}"
    )
    await callback.message.edit_text(text, reply_markup=program_kb(slug))
    await callback.answer()


@dp.callback_query(F.data.startswith("m:"))
async def cb_metros(callback: types.CallbackQuery) -> None:
    slug = callback.data.split(":", 1)[1]
    if slug not in data.PROGRAMS:
        await callback.answer("Программа не найдена", show_alert=True)
        return
    await callback.message.edit_text(
        "Выберите метро — покажу даты рядом:",
        reply_markup=metros_kb(slug),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("ms:"))
async def cb_dates(callback: types.CallbackQuery) -> None:
    _, slug, index = callback.data.split(":")
    metros = data.metros_for(slug)
    if int(index) >= len(metros):
        await callback.answer("Метро не найдено", show_alert=True)
        return
    metro = metros[int(index)]
    await callback.message.edit_text(
        f"{data.PROGRAMS[slug]['title']}\n{metro}\n\nВыберите дату:",
        reply_markup=dates_kb(slug, metro),
    )
    await callback.answer()


@dp.callback_query(F.data == "schedule")
async def cb_schedule(callback: types.CallbackQuery) -> None:
    await callback.message.edit_text(
        "Все даты на декабрь — нажмите на удобную:",
        reply_markup=schedule_kb(),
    )
    await callback.answer()


# ---------- запись ----------
@dp.callback_query(F.data.startswith("ds:"))
async def cb_slot(callback: types.CallbackQuery, state: FSMContext) -> None:
    slot_id = int(callback.data.split(":")[1])
    slot = data.slot(slot_id)
    if slot is None:
        await callback.answer("Дата не найдена", show_alert=True)
        return

    if db.already_booked(callback.from_user.id, str(slot_id)):
        await callback.answer("Вы уже записаны на эту дату", show_alert=True)
        return

    await state.clear()
    await state.update_data(kind="slot", slot_id=slot_id)
    await state.set_state(Form.name)

    program = data.PROGRAMS[slot["program"]]
    await callback.message.answer(
        f"{program['title']}\n{data.human_date(slot['date'])}, {slot['time']}, {slot['metro']}\n\n"
        "Как вас зовут?",
    )
    await callback.answer()


@dp.callback_query(F.data == "want")
async def cb_want(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.update_data(kind="free")
    await state.set_state(Form.name)
    await callback.message.answer(
        "Хорошо. Напишите, как вас зовут — и я свяжусь с вами по поводу встреч.",
    )
    await callback.answer()


@dp.message(Form.name, F.text)
async def step_name(message: types.Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 2:
        await message.answer("Напишите, пожалуйста, имя — хотя бы две буквы.")
        return

    await state.update_data(name=name[:60])
    await state.set_state(Form.phone)
    await message.answer(
        "Оставьте телефон — по нему свяжусь, если что-то изменится.",
        reply_markup=phone_kb(),
    )


@dp.message(Form.phone, F.contact)
async def step_contact(message: types.Message, state: FSMContext) -> None:
    assert message.contact is not None
    await _take_phone(message, state, message.contact.phone_number)


@dp.message(Form.phone, F.text)
async def step_phone(message: types.Message, state: FSMContext) -> None:
    await _take_phone(message, state, message.text or "")


async def _take_phone(message: types.Message, state: FSMContext, raw: str) -> None:
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) < 10:
        await message.answer("Номер неполный. Напишите в формате +7 999 123-45-67.")
        return

    phone = ("+" + digits) if raw.strip().startswith("+") else digits
    await state.update_data(phone=phone)
    await message.answer("Записал.", reply_markup=ReplyKeyboardRemove())

    info = await state.get_data()
    if info.get("kind") == "free":
        await state.set_state(Form.comment)
        await message.answer(
            "Если хотите, добавьте пару слов: какая встреча интересна или что важно учесть.",
            reply_markup=skip_kb(),
        )
        return

    slot = data.slot(int(info["slot_id"]))
    program = data.PROGRAMS[slot["program"]]
    await state.set_state(None)
    await message.answer(
        "Проверьте заявку:\n\n"
        f"{program['title']}\n"
        f"{data.human_date(slot['date'])}, {slot['time']}\n"
        f"{slot['metro']}\n"
        f"{program['price_text']}\n\n"
        f"Имя: {info['name']}\n"
        f"Телефон: {phone}",
        reply_markup=confirm_kb(),
    )


@dp.message(Form.comment, F.text)
async def step_comment(message: types.Message, state: FSMContext) -> None:
    await state.update_data(comment=(message.text or "").strip()[:300])
    await _save_free(message, state)


@dp.callback_query(F.data == "skip_comment")
async def cb_skip_comment(callback: types.CallbackQuery, state: FSMContext) -> None:
    await state.update_data(comment="")
    await callback.message.edit_text("Спасибо!")
    await _save_free(callback.message, state, from_callback=True)
    await callback.answer()


async def _save_free(message: types.Message, state: FSMContext, from_callback: bool = False) -> None:
    info = await state.get_data()
    await state.clear()
    request_id = db.add_request(
        user_id=message.chat.id,
        username="",
        name=info.get("name", ""),
        phone=info.get("phone", ""),
        program="",
        metro="",
        day="",
        time="",
        price=0,
        comment=info.get("comment", ""),
        kind="free",
    )
    await _notify_admin(request_id)
    await _push_sheet(request_id)
    text = (
        "Спасибо! Заявка у меня.\n\n"
        f"Имя: {info.get('name')}\nТелефон: {info.get('phone')}\n\n"
        "Свяжусь с вами лично и расскажу про встречи."
    )
    if from_callback:
        await message.answer(text, reply_markup=main_kb())
    else:
        await message.answer(text, reply_markup=main_kb())


@dp.callback_query(F.data == "cf")
async def cb_confirm(callback: types.CallbackQuery, state: FSMContext) -> None:
    info = await state.get_data()
    slot_id = int(info.get("slot_id") or 0)
    slot = data.slot(slot_id)
    if slot is None:
        await callback.answer("Не нашёл данные, начните заново", show_alert=True)
        await state.clear()
        return

    await state.clear()
    program = data.PROGRAMS[slot["program"]]
    request_id = db.add_request(
        user_id=callback.from_user.id,
        username=callback.from_user.username or "",
        name=info.get("name", ""),
        phone=info.get("phone", ""),
        program=program["title"],
        metro=slot["metro"],
        day=slot["date"],
        time=slot["time"],
        price=program["price"],
        comment=f"slot:{slot_id}",
        kind="slot",
    )

    await callback.message.edit_text(
        "Готово, вы записаны.\n\n"
        f"{program['title']}\n"
        f"{data.human_date(slot['date'])}, {slot['time']}\n"
        f"{slot['metro']}\n\n"
        "Накануне напомню. Если планы изменятся — напишите мне.",
        reply_markup=main_kb(),
    )
    await callback.answer("Запись создана")

    await _notify_admin(request_id)
    await _push_sheet(request_id)


# ---------- уведомления ----------
async def _notify_new_user(user: types.User, source: str) -> None:
    """Сообщает организатору о первом заходе человека в бота."""
    if not ADMIN_ID or bot is None:
        return
    try:
        await bot.send_message(
            ADMIN_ID,
            "Новый человек в боте\n\n"
            f"{user.full_name}\n"
            f"@{user.username or 'нет'} · id {user.id}\n"
            f"Источник: {source}\n\n"
            "Пока ничего не записал — можно написать лично.",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Не удалось уведомить о новом человеке: %s", exc)


async def _push_visit(user: types.User, source: str, is_new: bool) -> None:
    """Отправляет отметку о заходе в лист «Заходы»."""
    if not (SHEETS_URL and SHEETS_TOKEN):
        return
    payload = {
        "token": SHEETS_TOKEN,
        "kind": "visit",
        "user_id": user.id,
        "username": user.username or "",
        "name": user.full_name or "",
        "source": source,
        "visit": "первый" if is_new else "повторный",
        "created": datetime.now(ZoneInfo(TZ)).strftime("%d.%m.%Y %H:%M"),
    }
    try:
        async with ClientSession(timeout=ClientTimeout(total=12)) as session:
            async with session.post(SHEETS_URL, json=payload) as resp:
                await resp.text()
    except Exception as exc:  # noqa: BLE001
        log.warning("Заходы не записались: %s", exc)


async def _notify_admin(request_id: int) -> None:
    if not ADMIN_ID or bot is None:
        return
    row = db.request(request_id)
    if row is None:
        return

    if row["kind"] == "free":
        text = (
            "Новая заявка (без программы)\n\n"
            f"{row['name']}, {row['phone']}\n"
            f"@{row['username'] or 'нет'} · id {row['user_id']}\n"
            f"Комментарий: {row['comment'] or '—'}"
        )
    else:
        text = (
            "Новая запись\n\n"
            f"{row['program']}\n"
            f"{data.human_date(row['day'])}, {row['time']}\n"
            f"{row['metro']}\n"
            f"{row['name']}, {row['phone']}\n"
            f"@{row['username'] or 'нет'} · заявка {request_id}"
        )
    try:
        await bot.send_message(ADMIN_ID, text)
    except Exception as exc:  # noqa: BLE001
        log.warning("Не удалось уведомить админа: %s", exc)


async def _push_sheet(request_id: int) -> None:
    if not (SHEETS_URL and SHEETS_TOKEN):
        return
    row = db.request(request_id)
    if row is None:
        return

    payload = {
        "token": SHEETS_TOKEN,
        "id": row["id"],
        "created": row["created_at"],
        "name": row["name"],
        "phone": row["phone"],
        "program": row["program"] or "Заявка без программы",
        "metro": row["metro"] or "",
        "date": row["day"] or "",
        "time": row["time"] or "",
        "price": row["price"] or 0,
        "comment": row["comment"] if row["kind"] == "free" else "",
        "username": row["username"] or "",
        "user_id": row["user_id"],
    }
    try:
        async with ClientSession(timeout=ClientTimeout(total=12)) as session:
            async with session.post(SHEETS_URL, json=payload) as resp:
                await resp.text()
    except Exception as exc:  # noqa: BLE001
        log.warning("Таблица недоступна: %s", exc)


# ---------- админка ----------
@dp.message(Command("admin"))
async def cmd_admin(message: types.Message) -> None:
    if message.from_user.id != ADMIN_ID:
        return

    today = db.today_iso()
    rows = db.recent(10)
    total, amount = db.stats()
    people, booked = db.visitors_stats()

    lines = [
        f"Всего заявок: {total} · сумма {amount} ₽",
        f"Заходили в бота: {people} · записались: {booked}",
        "",
    ]
    if rows:
        lines.append("Последние:")
        for r in rows:
            when = f"{data.human_date(r['day'])}, {r['time']}" if r["day"] else "без даты"
            lines.append(
                f"{r['name']}, {r['phone']} — {r['program'] or 'заявка'} · {when}"
            )
    else:
        lines.append("Заявок пока нет.")

    await message.answer("\n".join(lines))


# ---------- напоминания ----------
async def reminder_loop() -> None:
    """Раз в 10 минут проверяет, кому напомнить о завтрашней встрече."""
    tz = ZoneInfo(TZ)
    while True:
        try:
            now = datetime.now(tz)
            tomorrow = (now.date() + timedelta(days=1)).isoformat()
            if 9 <= now.hour <= 21:
                for row in db.due_reminders(tomorrow):
                    if bot is None:
                        break
                    try:
                        await bot.send_message(
                            row["user_id"],
                            f"Напоминаю: завтра в {row['time']} — {row['program']}, "
                            f"{row['metro']}.\n\n"
                            "Если планы изменились, напишите мне — освобожу место для другой.",
                        )
                        db.mark_reminded(row["id"])
                    except Exception as exc:  # noqa: BLE001
                        log.warning("Напоминание не ушло (%s): %s", row["user_id"], exc)
        except Exception as exc:  # noqa: BLE001
            log.warning("Ошибка напоминаний: %s", exc)
        await asyncio.sleep(600)


# ---------- запуск ----------
async def web_server() -> None:
    app = web.Application()

    async def health(_request: web.Request) -> web.Response:
        return web.Response(text="ok")

    app.router.add_get("/", health)
    app.router.add_get("/healthz", health)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", "8080"))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("Веб-сервер на порту %s", port)


def build_session() -> AiohttpSession:
    proxy_url = (os.getenv("HTTPS_PROXY") or "").strip()
    if proxy_url.startswith("socks5h://"):
        proxy_url = proxy_url.replace("socks5h://", "socks5://", 1)
    return AiohttpSession(proxy=proxy_url) if proxy_url else AiohttpSession()


async def main() -> None:
    global bot

    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN не задан")

    db.init_db()
    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=build_session(),
    )

    log.info("Бот %s запущен", data.BOT_NAME)
    asyncio.create_task(web_server())
    asyncio.create_task(reminder_loop())

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot, allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as exc:
        log.info("Остановка: %s", exc or "signal")
