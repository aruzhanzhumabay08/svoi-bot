Claude
Claude Desktop (macOS), Connected

























Bot · PY
# -*- coding: utf-8 -*-
"""
Свои — Telegram-бот для первокурсников-иностранцев в Китае (HITSZ).
 
Как отвечает:
  • Кнопки по категориям + раздел «Кампус».
  • Вопрос своими словами → ИИ. Если ответ есть в твоей базе (svoi_knowledge.json)
    — отвечает точно. Если вопроса в базе нет — всё равно помогает, но помечает
    ответ знаком ⚠️ («не из проверенной базы, уточни»).
 
Аналитика (чтобы видеть, пользуются ли люди):
  • /stats — сводка (только для владельца): сколько людей, вопросов, и какие
    вопросы бот не смог закрыть из базы (это твой список, что дописать).
  • /myid  — узнать свой Telegram ID (нужен один раз для настройки владельца).
  • Каждый «пробел» (вопрос не из базы) бот шлёт тебе в личку — так ты копишь их
    навсегда, даже если хостинг перезапустится.
 
Переменные окружения (в Railway → Variables):
  TELEGRAM_TOKEN  — токен бота от @BotFather               (обязательно)
  GEMINI_API_KEY  — бесплатный ключ из Google AI Studio     (для режима ИИ)
  GEMINI_MODEL    — имя модели (по умолчанию актуальное)     (необязательно)
  ADMIN_CHAT_ID   — твой Telegram ID (узнать: /myid)         (для /stats и уведомлений)
"""
 
import os
import json
import asyncio
import logging
from collections import deque
 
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
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "").strip()
 
HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "svoi_knowledge.json"), "r", encoding="utf-8") as f:
    KB = json.load(f)
 
CATS = KB["cats"]            # {'wechat': 'Деньги и WeChat', ...}
FAQ = KB["faq"]             # [{cat, q, a, terms}, ...]
CAMPUS = KB["campus"]        # [{name, cn, tip}, ...]
 
# ---------- простая аналитика (в памяти, сбрасывается при перезапуске) ----------
STATS = {"users": set(), "questions": 0, "from_base": 0, "general": 0, "empty": 0}
RECENT_GAPS = deque(maxlen=40)   # вопросы, которых нет в базе
 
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
            "У тебя есть база знаний ниже: раздел вопросов-ответов и раздел КАМПУС "
            "(столовые, общаги, банк, офисы, корпуса). Оба раздела — часть базы.\n"
            "Пользователь может прислать короткое слово или тему («столовая», «общага», "
            "«виза», «банк») — восприми как тему и найди подходящее в базе, даже если "
            "формулировка не совпадает дословно.\n\n"
            "КАК ОТВЕЧАТЬ:\n"
            "1) Если вопрос покрыт базой — отвечай прямо, тепло, БЕЗ пометок.\n"
            "2) Если вопроса в базе нет, но он нормальный и по теме студенческой жизни "
            "(Шэньчжэнь, Китай, быт, учёба, адаптация, куда сходить, транспорт и т.п.) "
            "— помоги общим разумным ответом, но НАЧНИ со знака ⚠️ и короткой оговорки, "
            "что это не из проверенной базы. НЕ выдумывай точные локальные факты "
            "(адреса, цены, номера кабинетов) как достоверные — если не знаешь, скажи.\n"
            "3) Если вопрос вредный, опасный, оскорбительный, про здоровье/секс/политику/"
            "нелегальное, глубоко личный или вообще не про студенческую жизнь — НЕ "
            "отвечай по сути. Начни со знака ⚠️ и мягко скажи, что этого нет в базе и "
            "лучше спросить куратора или ISC (каб. H719).\n"
            "В конце ЛЮБОГО ответа со знаком ⚠️ добавляй отдельной строкой: "
            "«💬 Есть ещё вопросы? Напиши — передам создателям, чтобы добавить в базу.»\n"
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
            rows.append([InlineKeyboardButton(item["q"][:60], callback_data=f"q:{i}")])
    rows.append([InlineKeyboardButton("← Назад", callback_data="home")])
    return InlineKeyboardMarkup(rows)
 
 
def back_kb(cat: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("← Назад", callback_data=f"c:{cat}")]])
 
 
WELCOME = (
    "Привет! Я «Свои» 👋\n\n"
    "Помогаю пережить первый год в Китае: WeChat и деньги, симка, ВНЖ, "
    "куратор, элективы, стипендии, посещаемость, кампус.\n\n"
    "Выбери тему кнопкой ниже — или просто напиши вопрос своими словами."
)
 
 
def is_admin(update: Update) -> bool:
    return bool(ADMIN_CHAT_ID) and str(update.effective_user.id) == ADMIN_CHAT_ID
 
 
# ---------- хендлеры ----------
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(WELCOME, reply_markup=home_kb())
 
 
async def myid(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: `{update.effective_user.id}`\n"
        "Впиши его в переменную ADMIN_CHAT_ID на Railway, чтобы видеть /stats.",
        parse_mode="Markdown",
    )
 
 
async def stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("Эта команда только для владельца бота 🙂")
        return
    gaps = "\n".join(f"• {q}" for q in list(RECENT_GAPS)[-15:]) or "— пока нет"
    await update.message.reply_text(
        "📊 *Статистика* (с последнего перезапуска)\n\n"
        f"👤 Пользователей: {len(STATS['users'])}\n"
        f"❓ Вопросов задано: {STATS['questions']}\n"
        f"✅ Ответов из базы: {STATS['from_base']}\n"
        f"⚠️ Вне базы: {STATS['general']}\n"
        f"🤷 Без ответа: {STATS['empty']}\n\n"
        f"*Вопросы не из базы (что стоит добавить):*\n{gaps}",
        parse_mode="Markdown",
    )
 
 
async def notify_gap(ctx: ContextTypes.DEFAULT_TYPE, question: str):
    RECENT_GAPS.append(question)
    if ADMIN_CHAT_ID:
        try:
            await ctx.bot.send_message(
                ADMIN_CHAT_ID, f"🕳 Вопрос не из базы:\n«{question}»"
            )
        except Exception as e:
            log.warning("Не смог уведомить владельца: %s", e)
 
 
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
        item = FAQ[int(data[2:])]
        terms = ("\n\n🈶 " + " · ".join(item["terms"])) if item.get("terms") else ""
        await q.edit_message_text(
            f"*{item['q']}*\n\n{item['a']}{terms}", parse_mode="Markdown",
            reply_markup=back_kb(item["cat"]),
        )
 
 
async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    question = (update.message.text or "").strip()
    if not question:
        return
 
    STATS["users"].add(update.effective_user.id)
    STATS["questions"] += 1
 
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
        STATS["empty"] += 1
        await notify_gap(ctx, question)
        answer = ("⚠️ Пока не могу ответить точно. Лучше спроси куратора "
                  "или загляни в ISC (каб. H719) 🙏")
    elif answer.startswith("⚠️"):
        STATS["general"] += 1
        await notify_gap(ctx, question)
    else:
        STATS["from_base"] += 1
 
    await update.message.reply_text(answer, reply_markup=home_kb())
 
 
def main():
    if not TELEGRAM_TOKEN:
        raise SystemExit("Не задан TELEGRAM_TOKEN. Добавь его в переменные окружения.")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
 
    # Render даёт PORT и публичный адрес. Если WEBHOOK_URL задан — работаем через
    # webhook (бесплатный Web Service на Render). Если нет — обычный polling (локально).
    webhook_url = os.environ.get("WEBHOOK_URL", "").strip().rstrip("/")
    port = int(os.environ.get("PORT", "10000"))
    if webhook_url:
        log.info("Бот запущен (webhook) на %s", webhook_url)
        app.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path=TELEGRAM_TOKEN,
            webhook_url=f"{webhook_url}/{TELEGRAM_TOKEN}",
            allowed_updates=Update.ALL_TYPES,
        )
    else:
        log.info("Бот запущен (polling).")
        app.run_polling(allowed_updates=Update.ALL_TYPES)
 
 
if __name__ == "__main__":
    main()
 
