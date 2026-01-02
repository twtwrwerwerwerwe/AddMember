import asyncio
import logging
import os
import re
import random
import time
from typing import Dict, List
from collections import deque

from aiogram import Bot, Dispatcher
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State

from telethon import TelegramClient
from telethon.errors import FloodWaitError, SessionPasswordNeededError
from telethon.tl.functions.channels import JoinChannelRequest, InviteToChannelRequest
from telethon.tl.functions.contacts import GetContactsRequest

# ================= CONFIG =================
BOT_TOKEN = "8285605057:AAHSOXvaZate_B8E4jgBc627MHVRcc7X0Hc"
API_ID = 32460736
API_HASH = "285e2a8556652e6f4ffdb83658081031"

ADMIN_IDS = [7185954729]

SESSIONS_DIR = "sessions"
os.makedirs(SESSIONS_DIR, exist_ok=True)

logging.basicConfig(level=logging.INFO)

# ================= BOT =================
bot = Bot(BOT_TOKEN)
dp = Dispatcher()

# ================= FSM =================
class Auth(StatesGroup):
    phone = State()
    code = State()
    password = State()

class AddMembers(StatesGroup):
    link = State()

# ================= STORAGE =================
clients: Dict[str, TelegramClient] = {}
pending_auth = {}
selected_session: Dict[int, str] = {}  # Faqat 1 session
stop_flags: Dict[int, bool] = {}
session_flood_until: Dict[str, float] = {}
user_queue = deque()
added_counter: Dict[str, int] = {}

# ================= HELPERS =================
def is_admin(uid: int):
    return uid in ADMIN_IDS

def normalize_link(link: str):
    link = link.strip()
    if link.startswith("https://t.me/"):
        return link.replace("https://t.me/", "")
    if link.startswith("t.me/"):
        return link.replace("t.me/", "")
    return link.replace("@", "")

def main_menu(uid: int):
    kb = [
        [InlineKeyboardButton(text="➕ Raqam qo‘shish", callback_data="add")],
        [InlineKeyboardButton(text="📱 Sessionlar", callback_data="sessions")]
    ]
    if is_admin(uid):
        kb.append([InlineKeyboardButton(text="👥 Odam qo‘shish", callback_data="add_members")])
        kb.append([InlineKeyboardButton(text="⏹ Stop", callback_data="stop_all")])
        kb.append([InlineKeyboardButton(text="📊 Status", callback_data="status")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

# ================= START =================
@dp.message(CommandStart())
async def start(m: Message):
    await m.answer("👋 Bot ishga tushdi", reply_markup=main_menu(m.from_user.id))

# ================= AUTH =================
@dp.callback_query(lambda c: c.data == "add")
async def add_number(c: CallbackQuery, state: FSMContext):
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📞 Telefon yuborish", request_contact=True)]],
        resize_keyboard=True, one_time_keyboard=True
    )
    await c.message.answer("📞 Raqamni +998 bilan kiriting", reply_markup=kb)
    await state.set_state(Auth.phone)

@dp.message(Auth.phone)
async def get_phone(m: Message, state: FSMContext):
    phone = m.contact.phone_number if m.contact else m.text.strip()
    if not phone.startswith("+998"):
        return await m.answer("❌ +998 bilan boshlanishi shart")
    name = phone.replace("+", "")
    client = TelegramClient(f"{SESSIONS_DIR}/{name}", API_ID, API_HASH)
    await client.connect()
    try:
        await client.send_code_request(phone)
    except Exception as e:
        return await m.answer(f"❌ Kod yuborishda xatolik: {e}")
    pending_auth[m.from_user.id] = (client, phone, name)
    await m.answer("🔐 Kodni 12.345 formatda yuboring", reply_markup=None)
    await state.set_state(Auth.code)

@dp.message(Auth.code)
async def get_code(m: Message, state: FSMContext):
    if not re.match(r"\d{2}\.\d{3}", m.text):
        return await m.answer("❌ Format noto‘g‘ri")
    code = m.text.replace(".", "")
    client, phone, name = pending_auth[m.from_user.id]
    try:
        await client.sign_in(phone, code)
    except SessionPasswordNeededError:
        await m.answer("🔐 2-bosqichli parolni kiriting")
        await state.set_state(Auth.password)
        return
    except Exception as e:
        return await m.answer(f"❌ Kod noto‘g‘ri yoki boshqa xato: {e}")

    clients[name] = client
    await state.clear()
    await m.answer(f"✅ Session `{phone}` ulandi", reply_markup=main_menu(m.from_user.id))

@dp.message(Auth.password)
async def get_pass(m: Message, state: FSMContext):
    client, _, name = pending_auth[m.from_user.id]
    try:
        await client.sign_in(password=m.text.strip())
    except Exception as e:
        return await m.answer(f"❌ Parol noto‘g‘ri: {e}")
    clients[name] = client
    await state.clear()
    await m.answer(f"✅ Session `{name}` ulandi", reply_markup=main_menu(m.from_user.id))

# ================= SESSION MANAGEMENT =================
@dp.callback_query(lambda c: c.data == "sessions")
async def sessions(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("❌ Siz admin emassiz", show_alert=True)
    btns = []
    for s in clients:
        selected = selected_session.get(c.from_user.id)
        text = f"{s} ✅" if selected == s else f"{s} ➕"
        cb = f"select_{s}"
        btns.append([InlineKeyboardButton(text=text, callback_data=cb)])
    btns.append([InlineKeyboardButton(text="🔙 Ortga", callback_data="back")])
    await c.message.edit_text("📱 Session tanlash", reply_markup=InlineKeyboardMarkup(inline_keyboard=btns))

@dp.callback_query(lambda c: c.data.startswith("select_"))
async def select_session(c: CallbackQuery):
    s = c.data[7:]
    selected_session[c.from_user.id] = s
    await sessions(c)

# ================= ADD MEMBERS =================
@dp.callback_query(lambda c: c.data == "add_members")
async def ask_link(c: CallbackQuery, state: FSMContext):
    await c.message.answer("🔗 Guruh yoki kanal linkini yuboring")
    await state.set_state(AddMembers.link)

@dp.message(AddMembers.link)
async def start_add(m: Message, state: FSMContext):
    admin_id = m.from_user.id
    channel = normalize_link(m.text.strip())
    session_name = selected_session.get(admin_id)
    if not session_name:
        return await m.answer("❌ Avval session tanlang")
    stop_flags[admin_id] = False
    added_counter[session_name] = 0
    asyncio.create_task(add_members_worker(admin_id, session_name, channel))
    await state.clear()
    await m.answer("🚀 Qo‘shish boshlandi\n⛔ /stop bilan to‘xtatish mumkin")

@dp.message(lambda m: m.text == "/stop")
async def stop(m: Message):
    stop_flags[m.from_user.id] = True
    await m.answer("⛔ To‘xtatildi")

# ================= CORE LOGIC =================
async def collect_contacts(client: TelegramClient):
    users = []
    try:
        result = await client(GetContactsRequest(hash=0))
        users.extend(result.users)
    except:
        pass
    return users

async def add_members_worker(admin_id: int, session_name: str, channel: str):
    client = clients[session_name]
    await bot.send_message(admin_id, "📥 Kontaktlar yig‘ilmoqda...")
    contacts = await collect_contacts(client)
    for u in contacts:
        user_queue.append(u)
    await bot.send_message(admin_id, f"🚀 Qo‘shish boshlandi\n👥 Jami: {len(user_queue)}")

    while user_queue and not stop_flags.get(admin_id):
        if session_flood_until.get(session_name, 0) > time.time():
            await asyncio.sleep(2)
            continue
        user = user_queue.popleft()
        try:
            await client(InviteToChannelRequest(channel, [user]))
            added_counter[session_name] += 1
            await asyncio.sleep(random.uniform(2.5, 4.0))  # tez qo‘shish
        except FloodWaitError as e:
            session_flood_until[session_name] = time.time() + e.seconds + 2
            user_queue.appendleft(user)
        except:
            continue

    await bot.send_message(admin_id,
        f"🏁 Qo‘shish yakunlandi\n✅ `{session_name}` dan {added_counter[session_name]} ta odam qo‘shildi",
        parse_mode="Markdown")

# ================= STATUS / STOP ALL =================
@dp.callback_query(lambda c: c.data == "status")
async def status(c: CallbackQuery):
    admin_id = c.from_user.id
    session_name = selected_session.get(admin_id)
    if not session_name:
        return await c.answer("❌ Session tanlanmagan", show_alert=True)
    added = added_counter.get(session_name, 0)
    await c.answer(f"📊 `{session_name}` dan qo‘shilgan: {added}", show_alert=True)

@dp.callback_query(lambda c: c.data == "stop_all")
async def stop_all(c: CallbackQuery):
    stop_flags[c.from_user.id] = True
    await c.answer("⏹ Barcha jarayonlar to‘xtatildi", show_alert=True)

# ================= BACK =================
@dp.callback_query(lambda c: c.data == "back")
async def back(c: CallbackQuery):
    await c.message.edit_text("🏠 Bosh menyu", reply_markup=main_menu(c.from_user.id))

# ================= RUN =================
async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
