import os
import json
import time
from datetime import datetime
from typing import Dict, Any, Optional

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes
)

DATA_FILE = "april_tasks_data.json"
TOKEN_ENV = "TELEGRAM_BOT_TOKEN"

STATUS_LABELS = {
    "new": "🆕 Новый",
    "seen": "👀 Увидел",
    "doing": "🛠 Взял делать",
    "done": "✅ Сделал",
}

STATUS_ORDER = ["seen", "doing", "done"]  # три кнопки, которые присваивают статусы


def now_str() -> str:
    # локальное время машины
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_data() -> Dict[str, Any]:
    if not os.path.exists(DATA_FILE):
        return {"chats": {"main": None, "tasks": None}, "tasks": {}, "next_id": 1}
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        # если файл битый — создаём заново, но это редкость
        return {"chats": {"main": None, "tasks": None}, "tasks": {}, "next_id": 1}


def save_data(data: Dict[str, Any]) -> None:
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA_FILE)


def make_task_keyboard(task_id: int) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("👀 Увидел", callback_data=f"st:{task_id}:seen"),
            InlineKeyboardButton("🛠 Взял делать", callback_data=f"st:{task_id}:doing"),
            InlineKeyboardButton("✅ Сделал", callback_data=f"st:{task_id}:done"),
        ]
    ]
    return InlineKeyboardMarkup(keyboard)


def format_task_message(task: Dict[str, Any]) -> str:
    task_id = task["id"]
    text = task["text"]
    status = task.get("status", "new")
    status_line = STATUS_LABELS.get(status, status)

    created_at = task.get("created_at", "?")
    created_by = task.get("created_by_name", "кто-то")
    created_in = task.get("created_in_chat_title", "чат")

    last_by = task.get("last_updated_by_name")
    last_at = task.get("last_updated_at")

    parts = []
    parts.append(f"<b>Задача #{task_id}</b>")
    parts.append(f"{status_line}")
    parts.append("")
    parts.append(f"<b>Текст:</b> {escape_html(text)}")
    parts.append("")
    parts.append(f"<b>Создал:</b> {escape_html(created_by)}")
    parts.append(f"<b>Где создана:</b> {escape_html(created_in)}")
    parts.append(f"<b>Когда:</b> {escape_html(created_at)}")

    if last_by and last_at:
        parts.append("")
        parts.append(f"<b>Последнее изменение:</b> {escape_html(last_by)} — {escape_html(last_at)}")

    return "\n".join(parts)


def escape_html(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def guess_setup_role(chat_title: str) -> str:
    t = (chat_title or "").lower()
    if "задач" in t or "tasks" in t:
        return "tasks"
    return "main"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = (
        "Я готов.\n\n"
        "Команды:\n"
        "• /setup — выполнить в каждом чате (общем и задачнике)\n"
        "• /11 <текст> — создать задачу (в общем чате)\n"
        "• /help — подсказка"
    )
    await update.message.reply_text(msg)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = (
        "Как пользоваться:\n\n"
        "1) В общем чате: /setup\n"
        "2) В чате задач: /setup\n"
        "   (бот сам поймёт какой чат какой по названию; если не угадал — можно /setup main или /setup tasks)\n\n"
        "Создание задачи:\n"
        "• В общем чате напиши: /11 Купить воду\n\n"
        "Дальше задача появится в чате задач с кнопками статусов."
    )
    await update.message.reply_text(msg)


async def setup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    data = load_data()

    chat = update.effective_chat
    chat_id = chat.id
    chat_title = chat.title or (chat.username or "ЛС")

    # роль можно указать явно: /setup main или /setup tasks
    role: Optional[str] = None
    if context.args:
        arg = context.args[0].strip().lower()
        if arg in ("main", "общий", "general"):
            role = "main"
        elif arg in ("tasks", "задачи", "task"):
            role = "tasks"

    if role is None:
        role = guess_setup_role(chat_title)

    data["chats"][role] = chat_id
    save_data(data)

    await update.message.reply_text(
        f"✅ Сохранено.\nРоль чата: <b>{'ОБЩИЙ' if role=='main' else 'ЗАДАЧИ'}</b>\n"
        f"Название: <b>{escape_html(chat_title)}</b>\n"
        f"chat_id: <code>{chat_id}</code>",
        parse_mode=ParseMode.HTML,
    )


async def task_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    data = load_data()
    main_chat_id = data["chats"].get("main")
    tasks_chat_id = data["chats"].get("tasks")

    if not tasks_chat_id:
        await update.message.reply_text("❌ Не настроен чат задач. Выполни /setup в чате задач.")
        return

    # Разрешаем создавать задачи из любого чата, но логика — “создаётся из общего”
    # Если хочешь жёстко — можно ограничить только main_chat_id.
    if not context.args:
        await update.message.reply_text("Напиши так: /task <текст задачи>")
        return

    text = " ".join(context.args).strip()
    if not text:
        await update.message.reply_text("Пустая задача не годится 🙂 Напиши текст после /task")
        return

    task_id = int(data.get("next_id", 1))
    data["next_id"] = task_id + 1

    user = update.effective_user
    created_by = user.full_name if user else "кто-то"

    created_in_chat = update.effective_chat
    created_in_title = created_in_chat.title or (created_in_chat.username or "ЛС")

    task = {
        "id": task_id,
        "text": text,
        "status": "new",  # важно: НЕ "seen"
        "created_at": now_str(),
        "created_by_name": created_by,
        "created_in_chat_title": created_in_title,
        "tasks_message_id": None,
        "last_updated_by_name": None,
        "last_updated_at": None,
    }

    # отправляем в чат задач
    sent = await context.bot.send_message(
        chat_id=tasks_chat_id,
        text=format_task_message(task),
        parse_mode=ParseMode.HTML,
        reply_markup=make_task_keyboard(task_id),
        disable_web_page_preview=True,
    )

    task["tasks_message_id"] = sent.message_id
    data["tasks"][str(task_id)] = task
    save_data(data)

    await update.message.reply_text(
        f"✅ Создал задачу #{task_id} и отправил в чат задач."
    )


async def on_status_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    data = load_data()
    payload = (query.data or "").split(":")
    if len(payload) != 3 or payload[0] != "st":
        return

    task_id_s = payload[1]
    new_status = payload[2]

    if new_status not in STATUS_LABELS:
        return

    task = data["tasks"].get(task_id_s)
    if not task:
        await query.edit_message_text("❌ Задача не найдена (возможно, база была очищена).")
        return

    user = update.effective_user
    who = user.full_name if user else "кто-то"

    task["status"] = new_status
    task["last_updated_by_name"] = who
    task["last_updated_at"] = now_str()

    data["tasks"][task_id_s] = task
    save_data(data)

    # обновляем сообщение в чате задач
    await query.edit_message_text(
        text=format_task_message(task),
        parse_mode=ParseMode.HTML,
        reply_markup=make_task_keyboard(int(task_id_s)),
        disable_web_page_preview=True,
    )


def main() -> None:
    token = os.getenv(TOKEN_ENV)
    if not token:
        raise RuntimeError(
            f"Не найдена переменная окружения {TOKEN_ENV}.\n"
            f"Задай её и запусти снова."
        )

    app = Application.builder().token(token).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("setup", setup))
    app.add_handler(CommandHandler("11", task_cmd))
    app.add_handler(CallbackQueryHandler(on_status_button))

    print("Bot is running...")
    app.run_polling(close_loop=False)


if __name__ == "__main__":
    main()
