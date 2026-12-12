import asyncio
import logging
import os
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder

# ----------------------------------------------------------------------
# SOZLAMALAR
# ----------------------------------------------------------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "9184730763:AAFJPpMT6yFo_0JutlimvA0AyIPQVehD85Y")
# Admin Telegram ID lari (vergul bilan): "123456789,987654321"
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "0").split(",") if x.strip()}
DB_PATH = os.getenv("DB_PATH", "lessons.db")
PROTECT_VIDEOS = True  # True: videoni forward qilib / saqlab bo'lmaydi

DEFAULT_WELCOME = (
    "👋 <b>{name}</b>, xush kelibsiz!\n\n"
    "Kerakli darsni tanlang 👇"
)

# ----------------------------------------------------------------------
# BAZA
# ----------------------------------------------------------------------
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript(
    """
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS texts (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS admins (id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT UNIQUE, file_id TEXT, kind TEXT
);
"""
)
db.commit()


def get_welcome() -> str:
    r = db.execute("SELECT value FROM texts WHERE key='welcome'").fetchone()
    return r["value"] if r else DEFAULT_WELCOME


def main_menu():
    """Menyu = qo'shilgan darslar. Har bir dars alohida tugma."""
    kb = ReplyKeyboardBuilder()
    for r in db.execute("SELECT title FROM lessons ORDER BY id").fetchall():
        kb.button(text=r["title"])
    kb.adjust(2)
    return kb.as_markup(resize_keyboard=True, input_field_placeholder="Darsni tanlang 👇")


def admin_panel():
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Dars qo'shish", callback_data="adm:add")
    kb.button(text="🗑 Dars o'chirish", callback_data="adm:del")
    kb.button(text="✏️ Salomlashuv matni", callback_data="adm:welcome")
    kb.button(text="📢 Xabar yuborish", callback_data="adm:bc")
    kb.button(text="📊 Statistika", callback_data="adm:stat")
    kb.button(text="👤 Adminlar", callback_data="adm:admins")
    kb.adjust(2)
    return kb.as_markup()


class AddLesson(StatesGroup):
    video = State()
    title = State()


class EditWelcome(StatesGroup):
    text = State()


class Broadcast(StatesGroup):
    msg = State()


class AddAdmin(StatesGroup):
    uid = State()


dp = Dispatcher(storage=MemoryStorage())


def is_owner(uid: int) -> bool:
    """Bosh admin (ADMIN_IDS dagilar): boshqa adminlarni qo'sha va o'chira oladi."""
    return uid in ADMIN_IDS


def is_admin(uid: int) -> bool:
    if uid in ADMIN_IDS:
        return True
    return db.execute("SELECT 1 FROM admins WHERE id=?", (uid,)).fetchone() is not None


# ----------------------------------------------------------------------
# UMUMIY BUYRUQLAR
# ----------------------------------------------------------------------
@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    db.execute(
        "INSERT OR REPLACE INTO users(id, name) VALUES (?, ?)",
        (message.from_user.id, message.from_user.full_name),
    )
    db.commit()
    text = get_welcome().replace("{name}", message.from_user.full_name)
    await message.answer(text, reply_markup=main_menu(), parse_mode="HTML")
    if is_admin(message.from_user.id):
        await message.answer("Siz adminsiz. Panel: /admin")


@dp.message(Command("id"))
async def my_id(message: Message):
    await message.answer(f"Sizning ID: <code>{message.from_user.id}</code>", parse_mode="HTML")


@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=main_menu())


@dp.message(Command("admin"))
async def admin_cmd(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer("🛠 <b>Admin panel</b>", reply_markup=admin_panel(), parse_mode="HTML")


# ----------------------------------------------------------------------
# ADMIN: DARS QO'SHISH (video yuboradi -> nom yozadi -> menyuga tugma qo'shiladi)
# ----------------------------------------------------------------------
@dp.callback_query(F.data == "adm:add")
async def adm_add(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return await call.answer()
    await state.set_state(AddLesson.video)
    await call.message.answer("🎥 Videoni yuboring (bekor qilish: /cancel)")
    await call.answer()


@dp.message(AddLesson.video, F.video | F.document)
async def adm_got_video(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    if message.video:
        file_id, kind = message.video.file_id, "video"
    else:
        file_id, kind = message.document.file_id, "document"
    await state.update_data(file_id=file_id, kind=kind)
    await state.set_state(AddLesson.title)
    await message.answer(
        "Dars nomini yozing. Masalan: <code>1-dars</code>\n"
        "(shu nom menyuda tugma bo'ladi)",
        parse_mode="HTML",
    )


@dp.message(AddLesson.video)
async def adm_not_video(message: Message):
    await message.answer("Iltimos, video yuboring (yoki /cancel).")


@dp.message(AddLesson.title, F.text)
async def adm_got_title(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    title = message.text.strip()
    if db.execute("SELECT 1 FROM lessons WHERE title=?", (title,)).fetchone():
        return await message.answer("Bunday nomli dars bor. Boshqa nom yozing.")
    data = await state.get_data()
    db.execute(
        "INSERT INTO lessons(title, file_id, kind) VALUES (?, ?, ?)",
        (title, data["file_id"], data["kind"]),
    )
    db.commit()
    await state.clear()

    kb = InlineKeyboardBuilder()
    kb.button(text="📢 Ha, xabar yuborilsin", callback_data="notify:yes")
    kb.button(text="Yo'q", callback_data="notify:no")
    kb.adjust(2)
    await message.answer(
        f"✅ <b>{title}</b> menyuga qo'shildi!\n\n"
        "Foydalanuvchilarga yangi dars haqida xabar yuboraymi?",
        reply_markup=kb.as_markup(),
        parse_mode="HTML",
    )
    # Adminning o'z menyusini yangilash
    await message.answer("Menyu yangilandi 👇", reply_markup=main_menu())


@dp.callback_query(F.data.startswith("notify:"))
async def adm_notify(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return await call.answer()
    if call.data.endswith("no"):
        await call.message.edit_text("Xo'p, xabar yuborilmadi.")
        return await call.answer()
    last = db.execute("SELECT title FROM lessons ORDER BY id DESC LIMIT 1").fetchone()
    await call.message.edit_text("Yuborilmoqda...")
    ok = fail = 0
    for r in db.execute("SELECT id FROM users").fetchall():
        try:
            await call.bot.send_message(
                r["id"], f"🆕 Yangi dars qo'shildi: <b>{last['title']}</b>",
                reply_markup=main_menu(), parse_mode="HTML",
            )
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await call.message.answer(f"📢 Yuborildi: {ok}, xato: {fail}")
    await call.answer()


# ----------------------------------------------------------------------
# ADMIN: DARS O'CHIRISH
# ----------------------------------------------------------------------
@dp.callback_query(F.data == "adm:del")
async def adm_del(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return await call.answer()
    rows = db.execute("SELECT id, title FROM lessons ORDER BY id").fetchall()
    if not rows:
        await call.message.answer("Darslar yo'q.")
        return await call.answer()
    kb = InlineKeyboardBuilder()
    for r in rows:
        kb.button(text=f"🗑 {r['title']}", callback_data=f"del:{r['id']}")
    kb.adjust(2)
    await call.message.answer("Qaysi darsni o'chiramiz?", reply_markup=kb.as_markup())
    await call.answer()


@dp.callback_query(F.data.startswith("del:"))
async def adm_del_do(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return await call.answer()
    db.execute("DELETE FROM lessons WHERE id=?", (int(call.data.split(":")[1]),))
    db.commit()
    await call.message.edit_text("✅ O'chirildi.")
    await call.message.answer("Menyu yangilandi 👇", reply_markup=main_menu())
    await call.answer()


# ----------------------------------------------------------------------
# ADMIN: SALOMLASHUV MATNI, XABAR YUBORISH, STATISTIKA
# ----------------------------------------------------------------------
@dp.callback_query(F.data == "adm:welcome")
async def adm_welcome(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return await call.answer()
    await state.set_state(EditWelcome.text)
    await call.message.answer(
        "Yangi salomlashuv matnini yuboring.\n"
        "<code>{name}</code> — foydalanuvchi ismi o'rniga qo'yiladi. (bekor: /cancel)",
        parse_mode="HTML",
    )
    await call.answer()


@dp.message(EditWelcome.text, F.text)
async def adm_welcome_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    db.execute(
        "INSERT OR REPLACE INTO texts(key, value) VALUES ('welcome', ?)", (message.html_text,)
    )
    db.commit()
    await state.clear()
    await message.answer("✅ Saqlandi.")


@dp.callback_query(F.data == "adm:bc")
async def adm_bc(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return await call.answer()
    await state.set_state(Broadcast.msg)
    await call.message.answer("Hammaga yuboriladigan xabarni yuboring (bekor: /cancel).")
    await call.answer()


@dp.message(Broadcast.msg)
async def adm_bc_send(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    ok = fail = 0
    for r in db.execute("SELECT id FROM users").fetchall():
        try:
            await message.copy_to(r["id"])
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await message.answer(f"📢 Yuborildi: {ok}, xato: {fail}")


@dp.callback_query(F.data == "adm:stat")
async def adm_stat(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return await call.answer()
    u = db.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
    n = db.execute("SELECT COUNT(*) c FROM lessons").fetchone()["c"]
    await call.message.answer(f"👥 Foydalanuvchilar: {u}\n🎬 Darslar: {n}")
    await call.answer()


# ----------------------------------------------------------------------
# ADMIN: ADMINLARNI BOSHQARISH (faqat bosh admin)
# ----------------------------------------------------------------------
async def show_admins(message: Message):
    rows = db.execute("SELECT id FROM admins ORDER BY rowid").fetchall()
    lines = ["👤 <b>Adminlar</b>", "", "Bosh adminlar:"]
    lines += [f"• <code>{i}</code>" for i in sorted(ADMIN_IDS)]
    lines.append("")
    lines.append("Qo'shilgan adminlar:" if rows else "Qo'shilgan adminlar yo'q.")
    lines += [f"• <code>{r['id']}</code>" for r in rows]
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Admin qo'shish", callback_data="adm:addadmin")
    for r in rows:
        kb.button(text=f"🗑 {r['id']}", callback_data=f"rmadmin:{r['id']}")
    kb.adjust(1, 2)
    await message.answer("\n".join(lines), reply_markup=kb.as_markup(), parse_mode="HTML")


@dp.callback_query(F.data == "adm:admins")
async def adm_admins(call: CallbackQuery):
    if not is_owner(call.from_user.id):
        await call.answer("Faqat bosh admin adminlarni boshqara oladi", show_alert=True)
        return
    await show_admins(call.message)
    await call.answer()


@dp.callback_query(F.data == "adm:addadmin")
async def adm_addadmin(call: CallbackQuery, state: FSMContext):
    if not is_owner(call.from_user.id):
        return await call.answer()
    await state.set_state(AddAdmin.uid)
    await call.message.answer(
        "Yangi adminning Telegram ID sini yuboring (faqat raqam).\n"
        "U botga /id yozsa, ID sini ko'radi. Bekor qilish: /cancel"
    )
    await call.answer()


@dp.message(AddAdmin.uid, F.text)
async def adm_addadmin_save(message: Message, state: FSMContext):
    if not is_owner(message.from_user.id):
        return
    txt = message.text.strip()
    if not txt.isdigit():
        return await message.answer("Faqat raqam yuboring (yoki /cancel).")
    db.execute("INSERT OR IGNORE INTO admins(id) VALUES (?)", (int(txt),))
    db.commit()
    await state.clear()
    await message.answer(f"✅ <code>{txt}</code> admin qilindi.", parse_mode="HTML")
    try:
        await message.bot.send_message(int(txt), "Siz admin qilindingiz. Panel: /admin")
    except Exception:
        pass  # u hali botni /start qilmagan bo'lishi mumkin


@dp.callback_query(F.data.startswith("rmadmin:"))
async def adm_rmadmin(call: CallbackQuery):
    if not is_owner(call.from_user.id):
        return await call.answer()
    db.execute("DELETE FROM admins WHERE id=?", (int(call.data.split(":")[1]),))
    db.commit()
    await call.message.edit_text("✅ Admin o'chirildi.")
    await call.answer()


# ----------------------------------------------------------------------
# FOYDALANUVCHI: dars tugmasi bosilganda o'sha video chiqadi
# (bu handler eng oxirida turishi kerak)
# ----------------------------------------------------------------------
@dp.message(F.text)
async def lesson_click(message: Message):
    db.execute(
        "INSERT OR IGNORE INTO users(id, name) VALUES (?, ?)",
        (message.from_user.id, message.from_user.full_name),
    )
    db.commit()
    r = db.execute("SELECT * FROM lessons WHERE title=?", (message.text.strip(),)).fetchone()
    if not r:
        return await message.answer("Darsni tugmalardan tanlang 👇", reply_markup=main_menu())
    caption = f"🎬 <b>{r['title']}</b>"
    send = message.answer_video if r["kind"] == "video" else message.answer_document
    await send(
        r["file_id"],
        caption=caption,
        parse_mode="HTML",
        protect_content=PROTECT_VIDEOS,
        reply_markup=main_menu(),  # menyuni doim yangilab turadi
    )


async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(BOT_TOKEN)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
