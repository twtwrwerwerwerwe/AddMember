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

logging.basicConfig(level=logging.WARNING)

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
selected_sessions: Dict[int, List[str]] = {}

stop_flags: Dict[int, bool] = {}
session_flood_until: Dict[str, float] = {}
user_queue = deque()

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
    if is_admin(uid):
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Raqam qo‘shish", callback_data="add")],
            [InlineKeyboardButton(text="📱 Sessionlar", callback_data="sessions")],
            [InlineKeyboardButton(text="👥 Odam qo‘shish", callback_data="add_members")]
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Raqam qo‘shish", callback_data="add")]
    ])

# ================= START =================

@dp.message(CommandStart())
async def start(m: Message):
    await m.answer("👋 Bot ishga tushdi", reply_markup=main_menu(m.from_user.id))

# ================= AUTH =================

@dp.callback_query(lambda c: c.data == "add")
async def add_number(c: CallbackQuery, state: FSMContext):
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📞 Telefon yuborish", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True
    )
    await c.message.answer("📞 Raqamni +998 bilan kiriting", reply_markup=kb)
    await state.set_state(Auth.phone)

@dp.message(Auth.phone)
async def get_phone(m: Message, state: FSMContext):
    phone = m.contact.phone_number if m.contact else m.text.strip()
    if not phone.startswith("+998"):
        return await m.answer("❌ +998 bilan bo‘lishi shart")

    name = phone.replace("+", "")
    client = TelegramClient(f"{SESSIONS_DIR}/{name}", API_ID, API_HASH)
    await client.connect()
    await client.send_code_request(phone)

    pending_auth[m.from_user.id] = (client, phone, name)
    await m.answer("🔐 Kodni 12.345 formatda yuboring")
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

    clients[name] = client
    await state.clear()
    await m.answer("✅ Session ulandi", reply_markup=main_menu(m.from_user.id))

@dp.message(Auth.password)
async def get_pass(m: Message, state: FSMContext):
    client, _, name = pending_auth[m.from_user.id]
    await client.sign_in(password=m.text.strip())
    clients[name] = client
    await state.clear()
    await m.answer("✅ Session ulandi", reply_markup=main_menu(m.from_user.id))

# ================= SESSION MANAGEMENT =================

@dp.callback_query(lambda c: c.data == "sessions")
async def sessions(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("❌ Siz admin emassiz", show_alert=True)

    user_selected = selected_sessions.get(c.from_user.id, [])
    btns = []

    for s in clients:
        if s in user_selected:
            btns.append([InlineKeyboardButton(text=f"{s} ❌", callback_data=f"remove_{s}")])
        else:
            btns.append([InlineKeyboardButton(text=f"{s} ➕", callback_data=f"pick_{s}")])

    btns.append([InlineKeyboardButton(text="🔙 Ortga", callback_data="back")])

    await c.message.edit_text(
        "📱 Session boshqaruvi",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=btns)
    )

@dp.callback_query(lambda c: c.data.startswith("pick_"))
async def pick_session(c: CallbackQuery):
    s = c.data[5:]
    selected_sessions.setdefault(c.from_user.id, []).append(s)
    await sessions(c)

@dp.callback_query(lambda c: c.data.startswith("remove_"))
async def remove_session(c: CallbackQuery):
    s = c.data[7:]
    if s in selected_sessions.get(c.from_user.id, []):
        selected_sessions[c.from_user.id].remove(s)
    await sessions(c)

# ================= ADD MEMBERS =================

@dp.callback_query(lambda c: c.data == "add_members")
async def ask_link(c: CallbackQuery, state: FSMContext):
    await c.message.answer("🔗 Guruh yoki kanal linkini yuboring")
    await state.set_state(AddMembers.link)

@dp.message(AddMembers.link)
async def start_add(m: Message, state: FSMContext):
    stop_flags[m.from_user.id] = False
    asyncio.create_task(worker(m.from_user.id, m.text.strip()))
    await state.clear()
    await m.answer("🚀 Qo‘shish boshlandi\n⛔ /stop bilan to‘xtatish mumkin")

@dp.message(lambda m: m.text == "/stop")
async def stop(m: Message):
    stop_flags[m.from_user.id] = True
    await m.answer("⛔ To‘xtatildi")

# ================= CORE LOGIC =================

async def collect_all_contacts(admin_id: int):
    user_queue.clear()
    seen = set()

    for s in selected_sessions.get(admin_id, []):
        client = clients[s]
        try:
            result = await client(GetContactsRequest(hash=0))
        except:
            continue

        for u in result.users:
            if u.id not in seen:
                seen.add(u.id)
                user_queue.append(u)

async def session_worker(admin_id: int, session_name: str, channel: str):
    client = clients[session_name]

    try:
        await client(JoinChannelRequest(channel))
    except:
        pass

    while not stop_flags.get(admin_id):
        if session_flood_until.get(session_name, 0) > time.time():
            await asyncio.sleep(2)
            continue

        if not user_queue:
            await asyncio.sleep(2)
            continue

        user = user_queue.popleft()

        try:
            await client(InviteToChannelRequest(channel, [user]))
            await asyncio.sleep(random.uniform(2.5, 4.0))

        except FloodWaitError as e:
            session_flood_until[session_name] = time.time() + e.seconds + 3
            user_queue.appendleft(user)

        except:
            continue

async def worker(admin_id: int, raw_link: str):
    channel = normalize_link(raw_link)
    session_flood_until.clear()

    sessions = selected_sessions.get(admin_id, [])
    if not sessions:
        await bot.send_message(admin_id, "❌ Session tanlanmagan")
        return

    await bot.send_message(admin_id, "📥 Kontaktlar yig‘ilmoqda...")
    await collect_all_contacts(admin_id)

    await bot.send_message(
        admin_id,
        f"🚀 Qo‘shish boshlandi\n👥 Jami: {len(user_queue)}"
    )

    tasks = [
        asyncio.create_task(session_worker(admin_id, s, channel))
        for s in sessions
    ]

    await asyncio.gather(*tasks)
    await bot.send_message(admin_id, "🏁 Qo‘shish yakunlandi")

# ================= BACK =================

@dp.callback_query(lambda c: c.data == "back")
async def back(c: CallbackQuery):
    await c.message.edit_text("🏠 Bosh menyu", reply_markup=main_menu(c.from_user.id))

# ================= RUN =================

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
