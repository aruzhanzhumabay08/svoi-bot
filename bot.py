# -*- coding: utf-8 -*-
"""
Свои — Telegram-бот для первокурсников-иностранцев в Китае (HITSZ).
Логика: кнопки по категориям + поиск/вопрос своими словами, на который
отвечает ИИ СТРОГО по твоей базе (svoi_knowledge.json). Чего в базе нет —
бот честно говорит «пока не знаю».

Что нужно, чтобы он работал (см. README.md, там по шагам):
  1) TELEGRAM_TOKEN  — токен бота от @BotFather
  2) GEMINI_API_KEY  — бесплатный ключ из Google AI Studio (для режима ИИ)
Оба ключа задаются как переменные окружения на хостинге (Railway/Render).
Если GEMINI_API_KEY не задан — бот всё равно работает, но только кнопками.
"""

import os
import json
import asyncio
import logging

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes,
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("svoi")

# ---------- настройки ----------
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODEL = os.environ.get("GEMINI_MODEL", "gemini-1.5-flash").strip()

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "svoi_knowledge.json"), "r", encoding="utf-8") as f:
    KB = json.load(f)

CATS = KB["cats"]            # {'wechat': 'Деньги и WeChat', ...}
FAQ = KB["faq"]             # [{cat, q, a, terms}, ...]
CAMPUS = KB["campus"]        # [{name, cn, tip}, ...]

# ---------- ИИ (Google Gemini), опционально ----------
_ai_model = None
if GEMINI_API_KEY:
    try:
        import google.generativeai as genai
        genai.configure(api_key=GEMINI_API_KEY)

        kb_text = "\n\n".join(
            f"[{CATS.get(x['cat'], x['cat'])}]\nВ: {x['q']}\nО: {x['a']}"
            for x in FAQ
        )
        campus_text = "\n".join(f"- {c['name']} ({c['cn']}): {c['tip']}" for c in CAMPUS)

        SYSTEM = (
            "Ты — «Свои», тёплый помощник для студентов из СНГ, которые впервые "
            "приехали учиться в Китай (университет HITSZ, Шэньчжэнь).\n"
            "Опирайся на базу знаний ниже — в ней есть и вопросы-ответы, и раздел "
            "КАМПУС (столовые, общаги, банк, офисы, корпуса). Раздел КАМПУС — тоже "
            "часть базы, используй его наравне с вопросами-ответами.\n"
            "Пользователь может прислать короткое слово или тему (например «столовая», "
            "«общага», «виза», «симка», «банк») — восприми это как тему и найди в базе "
            "подходящую инфу, даже если формулировка не совпадает дословно "
            "(«столовая» = «столовые», «общага» = «общаги» и т.п.).\n"
            "Отвечай ТОЛЬКО по базе, ничего не выдумывай. Говори «пока не знаю» лишь "
            "тогда, когда в базе действительно нет ничего близкого по теме — и тогда "
            "предложи спросить куратора или заглянуть в ISC (каб. H719).\n"
            "Пиши по-русски, коротко, по-дружески, на «ты».\n\n"
            "=== БАЗА ЗНАНИЙ (вопросы-ответы) ===\n" + kb_text +
            "\n\n=== КАМПУС ===\n" + campus_text
        )
        _ai_model = genai.GenerativeModel(MODEL, system_instruction=SYSTEM)
        log.info("ИИ включён, модель %s", MODEL)
    except Exception as e:
        log.warning("ИИ не запустился (%s). Работаю только кнопками.", e)
        _ai_model = None


def ai_answer(question: str) -> str:
    """Синхронный вызов Gemini. Вызывается через asyncio.to_thread."""
    resp = _ai_model.generate_content(question)
    return (getattr(resp, "text", "") or "").strip()


# ---------- клавиатуры ----------
def home_kb() -> InlineKeyboardMarkup:
    rows, row = [], []
    for key, name in CATS.items():
        row.append(InlineKeyboardButton(name, callback_data=f"c:{key}"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("🗺️ Кампус", callback_data="campus")])
    return InlineKeyboardMarkup(rows)


def cat_kb(cat: str) -> InlineKeyboardMarkup:
    rows = []
    for i, item in enumerate(FAQ):
        if item["cat"] == cat:
            q = item["q"][:60]
            rows.append([InlineKeyboardButton(q, callback_data=f"q:{i}")])
    rows.append([InlineKeyboardButton("← Назад", callback_data="home")])
    return InlineKeyboardMarkup(rows)


def back_kb(cat: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:{cat}")]])


WELCOME = (
    "Привет! Я «Свои» 👋\n\n"
    "Помогаю пережить первый год в Китае: WeChat и деньги, симка, ВНЖ, "
    "куратор, элективы, стипендии, посещаемость, кампус.\n\n"
    "Выбери тему кнопкой ниже — или просто напиши вопрос своими словами, "
    "и я поищу ответ в базе."
)


# ---------- хендлеры ----------
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(WELCOME, reply_markup=home_kb())


async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data

    if data == "home":
        await q.edit_message_text(WELCOME, reply_markup=home_kb())

    elif data == "campus":
        text = "🗺️ *Где что на кампусе*\n\n" + "\n\n".join(
            f"*{c['name']}* ({c['cn']})\n{c['tip']}" for c in CAMPUS
        )
        await q.edit_message_text(
            text, parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data="home")]]),
        )

    elif data.startswith("c:"):
        cat = data[2:]
        await q.edit_message_text(
            f"*{CATS.get(cat, cat)}*\nВыбери вопрос:", parse_mode="Markdown",
            reply_markup=cat_kb(cat),
        )

    elif data.startswith("q:"):
        i = int(data[2:])
        item = FAQ[i]
        terms = ("\n\n🈶 " + " · ".join(item["terms"])) if item.get("terms") else ""
        await q.edit_message_text(
            f"*{item['q']}*\n\n{item['a']}{terms}", parse_mode="Markdown",
            reply_markup=back_kb(item["cat"]),
        )


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    question = (update.message.text or "").strip()
    if not question:
        return

    if _ai_model is None:
        await update.message.reply_text(
            "Режим ИИ пока выключен — выбери тему кнопками 👇", reply_markup=home_kb()
        )
        return

    await ctx.bot.send_chat_action(update.effective_chat.id, "typing")
    try:
        answer = await asyncio.to_thread(ai_answer, question)
    except Exception as e:
        log.warning("Ошибка ИИ: %s", e)
        answer = ""

    if not answer:
        answer = "Пока не знаю ответа на это. Спроси куратора или загляни в ISC (каб. H719) 🙏"
    await update.message.reply_text(answer, reply_markup=home_kb())


def main():
    if not TELEGRAM_TOKEN:
        raise SystemExit("Не задан TELEGRAM_TOKEN. Добавь его в переменные окружения.")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Бот запущен.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()

