import os
import sys
import logging
import asyncio
from datetime import datetime
from typing import Optional, Any, Dict

import aiohttp
from aiohttp import web
import aiosqlite
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, Router, F
from aiogram.types import (
    Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardRemove,
    ErrorEvent
)
from aiogram.filters import CommandStart, Command, Filter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.exceptions import TelegramRetryAfter, TelegramAPIError, TelegramBadRequest

# ==========================================
# 2. CONFIG
# ==========================================
current_dir = os.path.dirname(os.path.abspath(__file__))
env_path = os.path.join(current_dir, ".env")
load_dotenv(dotenv_path=env_path)

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID_STR = os.getenv("ADMIN_ID")

if not all([BOT_TOKEN, ADMIN_ID_STR]):
    sys.exit("Error: Missing variables in .env file. يرجى التأكد من كتابة BOT_TOKEN و ADMIN_ID بشكل صحيح.")

try:
    ADMIN_ID = int(ADMIN_ID_STR)
except ValueError:
    sys.exit("Error: ADMIN_ID must be an integer (أرقام فقط).")

DB_NAME = "cryptopuls.db"

# ==========================================
# 3. LOGGING
# ==========================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ==========================================
# 4. CONSTANTS & INITIALIZATION
# ==========================================
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
user_router = Router()
admin_router = Router()

CURRENCIES = ["USD", "EUR", "GBP", "SAR", "AED", "KWD", "QAR", "JOD", "EGP"]
# العملات التي ستعرض في القائمة الرئيسية للكريبتو
DISPLAY_CRYPTOS = ["BTC", "ETH", "TON", "USDT", "BNB", "SOL", "XRP", "DOGE", "ADA", "TRX"]

# قاموس ذكي يعالج الأسماء والأخطاء الإملائية الشائعة
CURRENCY_ALIASES = {
    "دولار": "USD", "دولار امريكي": "USD", "امريكي": "USD", "DOLLAR": "USD",
    "يورو": "EUR", "EURO": "EUR",
    "جنيه": "EGP", "جنية": "EGP", "جنيه مصري": "EGP", "جنية مصري": "EGP", "مصري": "EGP", "EGYPTIAN POUND": "EGP",
    "استرليني": "GBP", "جنيه استرليني": "GBP", "جنية استرليني": "GBP", "POUND": "GBP",
    "ريال": "SAR", "ريال سعودي": "SAR", "ريال سعودى": "SAR", "سعودي": "SAR",
    "درهم": "AED", "درهم اماراتي": "AED", "اماراتي": "AED",
    "دينار كويتي": "KWD", "كويتي": "KWD",
    "ريال قطري": "QAR", "قطري": "QAR",
    "دينار اردني": "JOD", "اردني": "JOD",
    "دينار بحريني": "BHD", "بحريني": "BHD",
    "ريال عماني": "OMR", "عماني": "OMR",
    "دينار عراقي": "IQD", "عراقي": "IQD",
    "ليرة لبنانية": "LBP", "لبناني": "LBP",
    "ليرة سورية": "SYP", "سوري": "SYP",
    "درهم مغربي": "MAD", "مغربي": "MAD",
    "دينار جزائري": "DZD", "جزائري": "DZD",
    "دينار تونسي": "TND", "تونسي": "TND",
    "دينار ليبي": "LYD", "ليبي": "LYD",
    "جنيه سوداني": "SDG", "جنية سوداني": "SDG", "سوداني": "SDG",
    "بيتكوين": "BTC", "بتكوين": "BTC", "BITCOIN": "BTC",
    "ايثريوم": "ETH", "اثريوم": "ETH", "ETHEREUM": "ETH",
    "تيثر": "USDT", "دولار رقمي": "USDT",
    "تون": "TON",
    "بينانس": "BNB", "عملة بينانس": "BNB",
    "سولانا": "SOL", "SOLANA": "SOL",
    "ريبل": "XRP", "RIPPLE": "XRP",
    "دوج": "DOGE", "دوجكوين": "DOGE",
    "كاردانو": "ADA",
    "ترون": "TRX"
}

def resolve_currency(user_input: str) -> str:
    val = user_input.strip().upper()
    val_clean = " ".join(val.split())
    return CURRENCY_ALIASES.get(val_clean, val)

# ==========================================
# 5. DATABASE FUNCTIONS
# ==========================================
async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                joined_at TEXT,
                last_active TEXT,
                is_banned INTEGER DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS forced_channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT UNIQUE,
                username TEXT,
                title TEXT,
                invite_link TEXT,
                is_active INTEGER DEFAULT 1
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        await db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('forced_sub_active', '1')")
        await db.commit()

async def update_user(user_id: int, username: str, first_name: str):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT INTO users (user_id, username, first_name, joined_at, last_active)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username=excluded.username,
                first_name=excluded.first_name,
                last_active=excluded.last_active
        """, (user_id, username, first_name, now, now))
        await db.commit()

async def get_user(user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cursor:
            return await cursor.fetchone()

# ==========================================
# 6. API CLIENT (النسخة الخارقة السريعة)
# ==========================================
async def get_currency_rates() -> Dict[str, float]:
    url = "https://open.er-api.com/v6/latest/USD"
    rates = {}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    api_rates = data.get("rates", {})
                    for curr, rate in api_rates.items():
                        rates[curr] = float(rate)
    except Exception as e:
        logger.error(f"Error fetching fiat from public API: {e}")
    return rates

async def get_crypto_prices() -> Dict[str, Dict]:
    crypto_data = {}
    try:
        # جلب جميع العملات من Binance
        async with aiohttp.ClientSession() as session:
            url = "https://api.binance.com/api/v3/ticker/24hr"
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    for item in data:
                        b_sym = item["symbol"]
                        if b_sym.endswith("USDT"):
                            sym = b_sym[:-4]
                            crypto_data[sym] = {
                                "name": sym,
                                "price_usd": float(item.get("lastPrice", 0)),
                                "price_egp": None, 
                                "change_24h": item.get("priceChangePercent", "0")
                            }
    except Exception as e:
        logger.error(f"Error fetching crypto from Binance: {e}")
    return crypto_data

async def convert_currency(amount: float, from_curr: str, to_curr: str) -> Optional[float]:
    fiat_rates = await get_currency_rates()
    crypto_data = await get_crypto_prices()

    def get_usd_value(sym: str) -> Optional[float]:
        if sym == "USD": return 1.0
        if fiat_rates and sym in fiat_rates: return 1.0 / fiat_rates[sym]
        if crypto_data and sym in crypto_data: return crypto_data[sym].get("price_usd")
        return None

    def get_rate_from_usd(sym: str) -> Optional[float]:
        if sym == "USD": return 1.0
        if fiat_rates and sym in fiat_rates: return fiat_rates[sym]
        if crypto_data and sym in crypto_data:
            price_usd = crypto_data[sym].get("price_usd")
            if price_usd: return 1.0 / price_usd
        return None

    usd_val_from = get_usd_value(from_curr)
    rate_to = get_rate_from_usd(to_curr)

    if usd_val_from is not None and rate_to is not None:
        try:
            amount_in_usd = amount * usd_val_from
            return amount_in_usd * rate_to
        except Exception as e:
            logger.error(f"Error calculating conversion: {e}")
    return None

async def get_market_summary() -> Optional[Dict]:
    return {
        "total_market_cap": "متوفر في الباقات المدفوعة",
        "volume_24h": "متوفر في الباقات المدفوعة",
        "change_24h": "متوفر في الباقات المدفوعة",
        "btc_dominance": "متوفر في الباقات المدفوعة"
    }

async def search_currency(query: str) -> Optional[Dict]:
    fiat = await get_currency_rates()
    query_upper = query.upper()
    
    if query_upper in fiat:
        rate = fiat[query_upper]
        usd_price = 1.0 / rate if rate > 0 else 0
        return {"name": query_upper, "price_usd": f"${usd_price:,.4f}"}
        
    crypto = await get_crypto_prices()
    if query_upper in crypto:
        return {"name": crypto[query_upper]["name"], "price_usd": f"${crypto[query_upper]['price_usd']:,.6f}"}
            
    return None

# ==========================================
# 7. HELPER FUNCTIONS
# ==========================================
async def check_forced_subscription(user_id: int) -> tuple[bool, Optional[InlineKeyboardMarkup]]:
    if user_id == ADMIN_ID:
        return True, None
        
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT value FROM settings WHERE key='forced_sub_active'") as cursor:
            row = await cursor.fetchone()
            if not row or row[0] != '1':
                return True, None
        
        async with db.execute("SELECT chat_id, title, invite_link FROM forced_channels") as cursor:
            channels = await cursor.fetchall()
            
    if not channels:
        return True, None

    unjoined = []
    for chat_id_str, title, invite_link in channels:
        try:
            member = await bot.get_chat_member(chat_id=chat_id_str, user_id=user_id)
            if member.status in ['left', 'kicked', 'restricted']:
                unjoined.append((title, invite_link))
        except TelegramAPIError:
            unjoined.append((title, invite_link))
            
    if unjoined:
        keyboard = []
        for title, link in unjoined:
            if link:
                keyboard.append([InlineKeyboardButton(text=f"📢 {title}", url=link)])
        keyboard.append([InlineKeyboardButton(text="✅ تحقق من الاشتراك", callback_data="check_sub")])
        return False, InlineKeyboardMarkup(inline_keyboard=keyboard)
        
    return True, None

# ==========================================
# 8. KEYBOARDS
# ==========================================
def get_main_keyboard(is_admin: bool = False):
    keyboard = [
        [KeyboardButton(text="💱 أسعار العملات"), KeyboardButton(text="🪙 أسعار الكريبتو")],
        [KeyboardButton(text="🔄 تحويل العملات"), KeyboardButton(text="🔍 بحث")],
        [KeyboardButton(text="📊 السوق"), KeyboardButton(text="ℹ️ معلومات")]
    ]
    if is_admin:
        keyboard.append([KeyboardButton(text="🛠 لوحة التحكم")])
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)

CANCEL_BTN = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="❌ إلغاء")]], resize_keyboard=True)

# ==========================================
# 9. FSM STATES
# ==========================================
class ConvertFSM(StatesGroup):
    amount = State()
    from_curr = State()
    to_curr = State()

class SearchFSM(StatesGroup):
    query = State()

class BroadcastFSM(StatesGroup):
    message = State()
    confirm = State()

class AddChannelFSM(StatesGroup):
    chat_id = State()
    invite_link = State()

class UserManageFSM(StatesGroup):
    search = State()
    ban = State()
    unban = State()

# ==========================================
# 10. FILTERS & MIDDLEWARES
# ==========================================
class IsAdminFilter(Filter):
    async def __call__(self, message: Message | CallbackQuery) -> bool:
        return message.from_user.id == ADMIN_ID

async def user_tracking_middleware(handler, event, data):
    user = event.from_user
    if user:
        await update_user(user.id, user.username, user.first_name)
        db_user = await get_user(user.id)
        if db_user and db_user[5] == 1: 
            if isinstance(event, Message):
                await event.answer("🚫 تم تقييد وصولك إلى البوت.")
            elif isinstance(event, CallbackQuery):
                await event.answer("🚫 تم تقييد وصولك إلى البوت.", show_alert=True)
            return
    return await handler(event, data)

dp.message.middleware(user_tracking_middleware)
dp.callback_query.middleware(user_tracking_middleware)

# ==========================================
# 11. USER HANDLERS
# ==========================================
@user_router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    is_subbed, markup = await check_forced_subscription(message.from_user.id)
    if not is_subbed:
        await message.answer("📌 يجب الاشتراك في القنوات التالية أولًا:", reply_markup=markup)
        return

    text = (
        "🪙 أهلاً بك في 𝑪𝒓𝒚𝒑𝒕𝒐𝑷𝒖𝒍𝒔\n\n"
        "📊 تابع أسعار العملات والكريبتو بأحدث البيانات المتاحة.\n"
        "اختر الخدمة التي تريدها من القائمة بالأسفل 👇"
    )
    await message.answer(text, reply_markup=get_main_keyboard(message.from_user.id == ADMIN_ID))

@user_router.callback_query(F.data == "check_sub")
async def check_sub_callback(call: CallbackQuery):
    is_subbed, markup = await check_forced_subscription(call.from_user.id)
    if is_subbed:
        await call.message.delete()
        await call.message.answer("✅ تم التحقق من اشتراكك بنجاح.", reply_markup=get_main_keyboard(call.from_user.id == ADMIN_ID))
    else:
        await call.answer("⚠️ لم يتم التحقق من اشتراكك في جميع القنوات.", show_alert=True)

@user_router.message(F.text == "❌ إلغاء")
async def cancel_handler(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is not None:
        await state.clear()
    await message.answer("تم إلغاء العملية.", reply_markup=get_main_keyboard(message.from_user.id == ADMIN_ID))

async def enforce_sub(message: Message) -> bool:
    is_subbed, markup = await check_forced_subscription(message.from_user.id)
    if not is_subbed:
        await message.answer("📌 يجب الاشتراك في القنوات التالية أولًا:", reply_markup=markup)
        return False
    return True

@user_router.message(F.text == "💱 أسعار العملات")
async def fiat_rates(message: Message):
    if not await enforce_sub(message): return
    await send_fiat_rates(message)

async def send_fiat_rates(message: Message | CallbackQuery):
    rates = await get_currency_rates()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    if not rates:
        text = "غير متاح حاليًا"
    else:
        text = "💱 أسعار العملات مقابل الجنيه المصري\n\n"
        flags = {"USD": "🇺🇸", "EUR": "🇪🇺", "GBP": "🇬🇧", "SAR": "🇸🇦", "AED": "🇦🇪", "KWD": "🇰🇼", "QAR": "🇶🇦", "JOD": "🇯🇴"}
        names = {"USD": "الدولار الأمريكي", "EUR": "اليورو", "GBP": "الجنيه الإسترليني", "SAR": "الريال السعودي", 
                 "AED": "الدرهم الإماراتي", "KWD": "الدينار الكويتي", "QAR": "الريال القطري", "JOD": "الدينار الأردني"}
        
        for curr, flag in flags.items():
            if curr in rates and "EGP" in rates:
                val = rates["EGP"] / rates.get(curr, 1) if curr != "USD" else rates.get("EGP")
                text += f"{flag} {names[curr]}\n1 {curr} = {val:.2f} EGP\n\n"
        text += f"🕒 آخر تحديث: {now}"

    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 تحديث الأسعار", callback_data="refresh_fiat")],
        [InlineKeyboardButton(text="🏠 الرئيسية", callback_data="home")]
    ])
    
    if isinstance(message, Message):
        await message.answer(text, reply_markup=markup)
    else:
        try:
            await message.message.edit_text(text, reply_markup=markup)
            await message.answer("تم التحديث")
        except TelegramBadRequest:
            await message.answer("البيانات محدثة بالفعل")

@user_router.callback_query(F.data == "refresh_fiat")
async def refresh_fiat_cb(call: CallbackQuery):
    is_subbed, _ = await check_forced_subscription(call.from_user.id)
    if not is_subbed: return
    await send_fiat_rates(call)

@user_router.message(F.text == "🪙 أسعار الكريبتو")
async def crypto_rates(message: Message):
    if not await enforce_sub(message): return
    await send_crypto_rates(message)

async def send_crypto_rates(message: Message | CallbackQuery):
    crypto_data = await get_crypto_prices()
    fiat_rates = await get_currency_rates()
    egp_rate = fiat_rates.get("EGP")
    
    if not crypto_data:
        text = "غير متاح حاليًا"
    else:
        text = "🪙 أسعار العملات الرقمية\n\n"
        for sym in DISPLAY_CRYPTOS:
            if sym in crypto_data:
                data = crypto_data[sym]
                text += f"🪙 {data['name']}\n"
                text += f"🔹 الرمز: {sym}\n"
                
                usd_price = data.get('price_usd')
                if usd_price:
                    text += f"💵 السعر: ${usd_price:,.2f}\n"
                    if egp_rate:
                        egp_price = usd_price * egp_rate
                        text += f"🇪🇬 السعر: {egp_price:,.2f} EGP\n"
                else:
                    text += "💵 السعر: غير متاح\n"
                    
                if data.get('change_24h'):
                    trend = "📈" if float(data['change_24h']) >= 0 else "📉"
                    text += f"{trend} تغير 24 ساعة: {data['change_24h']}%\n"
                text += "\n"

    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 تحديث الأسعار", callback_data="refresh_crypto")],
        [InlineKeyboardButton(text="🏠 الرئيسية", callback_data="home")]
    ])

    if isinstance(message, Message):
        await message.answer(text, reply_markup=markup)
    else:
        try:
            await message.message.edit_text(text, reply_markup=markup)
            await message.answer("تم التحديث")
        except TelegramBadRequest:
            await message.answer("البيانات محدثة بالفعل")

@user_router.callback_query(F.data == "refresh_crypto")
async def refresh_crypto_cb(call: CallbackQuery):
    is_subbed, _ = await check_forced_subscription(call.from_user.id)
    if not is_subbed: return
    await send_crypto_rates(call)

@user_router.message(F.text == "🔄 تحويل العملات")
async def start_convert(message: Message, state: FSMContext):
    if not await enforce_sub(message): return
    await state.set_state(ConvertFSM.amount)
    await message.answer("اكتب المبلغ الذي تريد تحويله:", reply_markup=CANCEL_BTN)

@user_router.message(ConvertFSM.amount)
async def process_amount(message: Message, state: FSMContext):
    try:
        amount = float(message.text)
        if amount <= 0:
            raise ValueError
        await state.update_data(amount=amount)
        await state.set_state(ConvertFSM.from_curr)
        await message.answer(
            "اكتب العملة المصدر (بالعربي أو بالإنجليزي).\n"
            "أمثلة:\n"
            "USD أو دولار\n"
            "EGP أو جنية\n"
            "BTC أو بتكوين"
        )
    except ValueError:
        await message.answer("⚠️ من فضلك أدخل مبلغًا صحيحًا أكبر من صفر.")

@user_router.message(ConvertFSM.from_curr)
async def process_from_curr(message: Message, state: FSMContext):
    resolved_curr = resolve_currency(message.text)
    await state.update_data(from_curr=resolved_curr)
    await state.set_state(ConvertFSM.to_curr)
    await message.answer(
        "اكتب العملة الهدف (بالعربي أو بالإنجليزي).\n"
        "أمثلة:\n"
        "EUR أو يورو\n"
        "SAR أو ريال سعودي\n"
        "USDT أو تيثر"
    )

@user_router.message(ConvertFSM.to_curr)
async def process_to_curr(message: Message, state: FSMContext):
    data = await state.get_data()
    amount = data['amount']
    from_curr = data['from_curr']
    to_curr = resolve_currency(message.text)
    await state.clear()
    
    msg = await message.answer("⏳ جاري التحويل...")
    result = await convert_currency(amount, from_curr, to_curr)
    
    markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 الرئيسية", callback_data="home")]])
    if result is not None:
        rate = result / amount
        text = (f"🔄 نتيجة التحويل\n\n{amount:,.2f} {from_curr} = {result:,.2f} {to_curr}\n\n"
                f"📊 السعر الحالي:\n1 {from_curr} = {rate:,.5f} {to_curr}")
    else:
        text = "⚠️ تعذر إتمام التحويل، يرجى التأكد من اسم العملة (تأكد من كتابة الرمز بشكل صحيح إذا لم يتعرف عليها بالعربي)."
        
    await msg.edit_text(text, reply_markup=markup)
    await message.answer("تم", reply_markup=get_main_keyboard(message.from_user.id == ADMIN_ID))

@user_router.message(F.text == "🔍 بحث")
async def start_search(message: Message, state: FSMContext):
    if not await enforce_sub(message): return
    await state.set_state(SearchFSM.query)
    await message.answer(
        "اكتب اسم أو رمز العملة للبحث عنها:\n"
        "أمثلة:\n"
        "BTC أو بيتكوين\n"
        "EGP أو جنية\n"
        "PEPE أو SHIB", 
        reply_markup=CANCEL_BTN
    )

@user_router.message(SearchFSM.query)
async def process_search(message: Message, state: FSMContext):
    query = resolve_currency(message.text)
    await state.clear()
    msg = await message.answer("⏳ جاري البحث...")
    result = await search_currency(query)
    
    markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 الرئيسية", callback_data="home")]])
    if result:
        text = f"✅ تم العثور على:\n\n🪙 {result.get('name', query)}\n🔹 السعر مقابل الدولار: {result.get('price_usd', 'غير متاح')}"
    else:
        text = "🔎 لم يتم العثور على العملة المطلوبة. تأكد من كتابة الاسم بشكل صحيح."
        
    await msg.edit_text(text, reply_markup=markup)
    await message.answer("القائمة الرئيسية", reply_markup=get_main_keyboard(message.from_user.id == ADMIN_ID))

@user_router.message(F.text == "📊 السوق")
async def market_summary(message: Message):
    if not await enforce_sub(message): return
    await send_market_summary(message)

async def send_market_summary(message: Message | CallbackQuery):
    data = await get_market_summary()
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 تحديث", callback_data="refresh_market")],
        [InlineKeyboardButton(text="🏠 الرئيسية", callback_data="home")]
    ])
    
    if not data:
        text = "⚠️ بيانات ملخص السوق غير متاحة حالياً."
    else:
        text = (f"📊 ملخص سوق الكريبتو\n\n"
                f"🪙 إجمالي القيمة السوقية: {data.get('total_market_cap', 'غير متاح')}\n"
                f"💵 حجم التداول خلال 24 ساعة: {data.get('volume_24h', 'غير متاح')}\n"
                f"📈 تغير السوق خلال 24 ساعة: {data.get('change_24h', 'غير متاح')}\n"
                f"₿ نسبة سيطرة Bitcoin: {data.get('btc_dominance', 'غير متاح')}")
                
    if isinstance(message, Message):
        await message.answer(text, reply_markup=markup)
    else:
        try:
            await message.message.edit_text(text, reply_markup=markup)
            await message.answer("تم التحديث")
        except TelegramBadRequest:
            await message.answer("البيانات محدثة بالفعل")

@user_router.callback_query(F.data == "refresh_market")
async def refresh_market_cb(call: CallbackQuery):
    is_subbed, _ = await check_forced_subscription(call.from_user.id)
    if not is_subbed: return
    await send_market_summary(call)

@user_router.message(F.text == "ℹ️ معلومات")
async def info_handler(message: Message):
    if not await enforce_sub(message): return
    text = ("🪙 𝑪𝒓𝒚𝒑𝒕𝒐𝑷𝒖𝒍𝒔\n\n"
            "📊 بوت لمتابعة أسعار العملات العالمية والعملات الرقمية.\n"
            "⚡ بيانات سريعة ومحدثة حسب مصدر الأسعار.\n\n"
            "🤖 @CPulsXBot")
    markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 الرئيسية", callback_data="home")]])
    await message.answer(text, reply_markup=markup)

@user_router.callback_query(F.data == "home")
async def go_home(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.delete()
    await call.message.answer("القائمة الرئيسية", reply_markup=get_main_keyboard(call.from_user.id == ADMIN_ID))

# ==========================================
# 12. ADMIN HANDLERS
# ==========================================
admin_router.message.filter(IsAdminFilter())
admin_router.callback_query.filter(IsAdminFilter())

def get_admin_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 الإحصائيات", callback_data="admin_stats"),
         InlineKeyboardButton(text="📢 إذاعة", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="📌 الاشتراك الإجباري", callback_data="admin_forced_sub"),
         InlineKeyboardButton(text="👥 المستخدمون", callback_data="admin_users")],
        [InlineKeyboardButton(text="❌ إغلاق", callback_data="admin_close")]
    ])

@admin_router.message(Command("admin"))
@admin_router.message(F.text == "🛠 لوحة التحكم")
async def admin_panel(message: Message):
    await message.answer("مرحبًا بك في لوحة تحكم 𝑪𝒓𝒚𝒑𝒕𝒐𝑷𝒖𝒍𝒔", reply_markup=get_admin_keyboard())

@admin_router.callback_query(F.data == "admin_home")
async def admin_home_cb(call: CallbackQuery):
    await call.message.edit_text("مرحبًا بك في لوحة تحكم 𝑪𝒓𝒚𝒑𝒕𝒐𝑷𝒖𝒍𝒔", reply_markup=get_admin_keyboard())

@admin_router.callback_query(F.data == "admin_close")
async def admin_close_cb(call: CallbackQuery):
    await call.message.delete()

# --- Stats ---
@admin_router.callback_query(F.data.in_({"admin_stats", "refresh_stats"}))
async def admin_stats(call: CallbackQuery):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today_str = datetime.now().strftime("%Y-%m-%d")
    
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c: total_users = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE last_active >= datetime('now', '-1 day')") as c: active_24h = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE joined_at LIKE ?", (f"{today_str}%",)) as c: new_today = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE is_banned=1") as c: banned_users = (await c.fetchone())[0]

    text = (f"📊 إحصائيات 𝑪𝒓𝒚𝒑𝒕𝒐𝑷𝒖𝒍𝒔\n\n"
            f"👥 إجمالي المستخدمين: {total_users}\n"
            f"🟢 النشطون خلال آخر 24 ساعة: {active_24h}\n"
            f"📅 المستخدمون الجدد اليوم: {new_today}\n"
            f"🚫 المستخدمون المحظورون: {banned_users}\n\n"
            f"🕒 آخر تحديث: {now_str}")
            
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 تحديث الإحصائيات", callback_data="refresh_stats")],
        [InlineKeyboardButton(text="🔙 لوحة الأدمن", callback_data="admin_home")]
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
        if call.data == "refresh_stats":
            await call.answer("تم التحديث")
    except TelegramBadRequest:
        await call.answer("محدثة بالفعل")

# --- Broadcast ---
@admin_router.callback_query(F.data == "admin_broadcast")
async def admin_broadcast(call: CallbackQuery, state: FSMContext):
    await state.set_state(BroadcastFSM.message)
    await call.message.edit_text("📢 أرسل الرسالة التي تريد إذاعتها إلى جميع المستخدمين.\n(يدعم نص، صورة، فيديو، ملف، صوت، تحويل)", 
                                 reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ إلغاء", callback_data="admin_home")]]))

@admin_router.message(BroadcastFSM.message)
async def broadcast_receive(message: Message, state: FSMContext):
    await state.update_data(msg_id=message.message_id, chat_id=message.chat.id)
    await state.set_state(BroadcastFSM.confirm)
    
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ بدء الإذاعة", callback_data="start_broadcast")],
        [InlineKeyboardButton(text="❌ إلغاء", callback_data="admin_home")]
    ])
    await message.answer("📢 هل تريد إرسال هذه الرسالة إلى جميع المستخدمين؟", reply_markup=markup)

@admin_router.callback_query(BroadcastFSM.confirm, F.data == "start_broadcast")
async def broadcast_start(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    
    msg_id = data['msg_id']
    from_chat_id = data['chat_id']
    
    await call.message.edit_text("⏳ جاري الإذاعة... يرجى الانتظار.")
    
    success = 0
    failed = 0
    
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id FROM users WHERE is_banned=0") as cursor:
            users = await cursor.fetchall()
            
    for (uid,) in users:
        try:
            await bot.copy_message(chat_id=uid, from_chat_id=from_chat_id, message_id=msg_id)
            success += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            try:
                await bot.copy_message(chat_id=uid, from_chat_id=from_chat_id, message_id=msg_id)
                success += 1
            except: failed += 1
        except Exception as e:
            logger.error(f"Failed to broadcast to {uid}: {e}")
            failed += 1
        
        await asyncio.sleep(0.05)
        
    text = f"✅ اكتملت الإذاعة.\n\n📤 تم الإرسال بنجاح: {success}\n❌ فشل الإرسال: {failed}"
    markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 لوحة الأدمن", callback_data="admin_home")]])
    await call.message.edit_text(text, reply_markup=markup)

# --- Forced Sub ---
def forced_sub_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ إضافة قناة", callback_data="fsub_add"),
         InlineKeyboardButton(text="➖ حذف قناة", callback_data="fsub_del")],
        [InlineKeyboardButton(text="📋 عرض القنوات", callback_data="fsub_list")],
        [InlineKeyboardButton(text="🟢 تشغيل", callback_data="fsub_on"),
         InlineKeyboardButton(text="🔴 إيقاف", callback_data="fsub_off")],
        [InlineKeyboardButton(text="🔙 لوحة الأدمن", callback_data="admin_home")]
    ])

@admin_router.callback_query(F.data == "admin_forced_sub")
async def fsub_panel(call: CallbackQuery):
    await call.message.edit_text("📌 إدارة الاشتراك الإجباري", reply_markup=forced_sub_kb())

@admin_router.callback_query(F.data == "fsub_on")
async def fsub_on(call: CallbackQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE settings SET value='1' WHERE key='forced_sub_active'")
        await db.commit()
    await call.answer("🟢 تم تشغيل الاشتراك الإجباري.", show_alert=True)

@admin_router.callback_query(F.data == "fsub_off")
async def fsub_off(call: CallbackQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE settings SET value='0' WHERE key='forced_sub_active'")
        await db.commit()
    await call.answer("🔴 تم إيقاف الاشتراك الإجباري.", show_alert=True)

@admin_router.callback_query(F.data == "fsub_list")
async def fsub_list(call: CallbackQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT title, username, invite_link FROM forced_channels") as c:
            channels = await c.fetchall()
            
    if not channels:
        text = "لا توجد قنوات مضافة حاليًا."
    else:
        text = "📌 قنوات الاشتراك الإجباري:\n\n"
        for i, (title, username, link) in enumerate(channels, 1):
            text += f"{i}. {title} "
            if username: text += f"(@{username})\n"
            else: text += f"({link})\n"
            
    markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 رجوع", callback_data="admin_forced_sub")]])
    await call.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)

@admin_router.callback_query(F.data == "fsub_add")
async def fsub_add(call: CallbackQuery, state: FSMContext):
    await state.set_state(AddChannelFSM.chat_id)
    markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ إلغاء", callback_data="admin_forced_sub")]])
    await call.message.edit_text("أرسل معرف القناة أو Chat ID.\nأمثلة:\n@CryptoPulsChannel\n-1001234567890", reply_markup=markup)

@admin_router.message(AddChannelFSM.chat_id)
async def fsub_process_id(message: Message, state: FSMContext):
    chat_id_str = message.text
    try:
        chat = await bot.get_chat(chat_id_str)
        member = await bot.get_chat_member(chat_id_str, bot.id)
        if member.status not in ['administrator', 'creator']:
            await message.answer("⚠️ البوت ليس أدمن في هذه القناة. يرجى رفع البوت كأدمن والمحاولة مجدداً.")
            return
            
        invite_link = chat.invite_link
        if not invite_link and not chat.username:
            await state.update_data(chat_id=chat_id_str, title=chat.title, username=chat.username)
            await state.set_state(AddChannelFSM.invite_link)
            await message.answer("القناة خاصة ولا يوجد رابط متاح، يرجى إرسال رابط الدعوة للقناة:")
            return
            
        link = f"https://t.me/{chat.username}" if chat.username else invite_link
        
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT OR IGNORE INTO forced_channels (chat_id, username, title, invite_link) VALUES (?, ?, ?, ?)",
                             (str(chat.id), chat.username, chat.title, link))
            await db.commit()
            
        await message.answer("✅ تم إضافة القناة إلى الاشتراك الإجباري.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 رجوع", callback_data="admin_forced_sub")]]))
        await state.clear()
    except TelegramAPIError as e:
        logger.error(f"Error adding channel: {e}")
        await message.answer("⚠️ تعذر الوصول للقناة. تأكد من المعرف وأن البوت أدمن فيها.")

@admin_router.message(AddChannelFSM.invite_link)
async def fsub_process_link(message: Message, state: FSMContext):
    data = await state.get_data()
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR IGNORE INTO forced_channels (chat_id, username, title, invite_link) VALUES (?, ?, ?, ?)",
                         (str(data['chat_id']), data['username'], data['title'], message.text))
        await db.commit()
    await message.answer("✅ تم إضافة القناة إلى الاشتراك الإجباري.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 رجوع", callback_data="admin_forced_sub")]]))
    await state.clear()

@admin_router.callback_query(F.data == "fsub_del")
async def fsub_del_list(call: CallbackQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT id, title FROM forced_channels") as c:
            channels = await c.fetchall()
            
    if not channels:
        await call.answer("لا توجد قنوات للحذف.", show_alert=True)
        return
        
    kb = []
    for cid, title in channels:
        kb.append([InlineKeyboardButton(text=f"🗑 {title}", callback_data=f"delchan_{cid}")])
    kb.append([InlineKeyboardButton(text="🔙 رجوع", callback_data="admin_forced_sub")])
    
    await call.message.edit_text("اختر القناة التي تريد حذفها:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

@admin_router.callback_query(F.data.startswith("delchan_"))
async def fsub_del_confirm(call: CallbackQuery):
    cid = call.data.split("_")[1]
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM forced_channels WHERE id = ?", (cid,))
        await db.commit()
    await call.answer("✅ تم حذف القناة.", show_alert=True)
    await fsub_del_list(call)

# --- Users Management ---
def users_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 البحث عن مستخدم", callback_data="um_search")],
        [InlineKeyboardButton(text="🚫 حظر مستخدم", callback_data="um_ban"),
         InlineKeyboardButton(text="✅ إلغاء حظر مستخدم", callback_data="um_unban")],
        [InlineKeyboardButton(text="🔙 لوحة الأدمن", callback_data="admin_home")]
    ])

@admin_router.callback_query(F.data == "admin_users")
async def admin_users_panel(call: CallbackQuery):
    await call.message.edit_text("👥 إدارة المستخدمين", reply_markup=users_kb())

@admin_router.callback_query(F.data == "um_search")
async def um_search_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(UserManageFSM.search)
    await call.message.edit_text("أرسل User ID أو Username للبحث:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ إلغاء", callback_data="admin_users")]]))

@admin_router.message(UserManageFSM.search)
async def um_search_exec(message: Message, state: FSMContext):
    query = message.text.replace("@", "")
    await state.clear()
    
    async with aiosqlite.connect(DB_NAME) as db:
        if query.isdigit():
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (int(query),)) as c:
                user = await c.fetchone()
        else:
            async with db.execute("SELECT * FROM users WHERE username = ?", (query,)) as c:
                user = await c.fetchone()
                
    if user:
        uid, uname, fname, joined, active, banned = user
        status = "محظور 🚫" if banned else "نشط ✅"
        text = (f"👤 الاسم: {fname}\n"
                f"🆔 User ID: `{uid}`\n"
                f"🔗 Username: @{uname}\n"
                f"📅 تاريخ الانضمام: {joined}\n"
                f"🕒 آخر نشاط: {active}\n"
                f"🚫 حالة الحظر: {status}")
    else:
        text = "⚠️ لم يتم العثور على المستخدم."
        
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 رجوع", callback_data="admin_users")]]), parse_mode="Markdown")

@admin_router.callback_query(F.data == "um_ban")
async def um_ban_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(UserManageFSM.ban)
    await call.message.edit_text("أرسل User ID لحظره:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ إلغاء", callback_data="admin_users")]]))

@admin_router.message(UserManageFSM.ban)
async def um_ban_exec(message: Message, state: FSMContext):
    await state.clear()
    try:
        uid = int(message.text)
        if uid == ADMIN_ID:
            await message.answer("لا يمكنك حظر الأدمن!")
            return
            
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("UPDATE users SET is_banned=1 WHERE user_id=?", (uid,))
            if db.total_changes == 0:
                await message.answer("⚠️ المستخدم غير موجود بقاعدة البيانات.")
                return
            await db.commit()
            
        await message.answer("🚫 تم حظر المستخدم.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 رجوع", callback_data="admin_users")]]))
    except ValueError:
        await message.answer("⚠️ User ID غير صالح.")

@admin_router.callback_query(F.data == "um_unban")
async def um_unban_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(UserManageFSM.unban)
    await call.message.edit_text("أرسل User ID لإلغاء حظره:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ إلغاء", callback_data="admin_users")]]))

@admin_router.message(UserManageFSM.unban)
async def um_unban_exec(message: Message, state: FSMContext):
    await state.clear()
    try:
        uid = int(message.text)
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("UPDATE users SET is_banned=0 WHERE user_id=?", (uid,))
            await db.commit()
        await message.answer("✅ تم إلغاء حظر المستخدم.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 رجوع", callback_data="admin_users")]]))
    except ValueError:
        await message.answer("⚠️ User ID غير صالح.")

# Unauthorized admin callback handler
@user_router.callback_query(F.data.startswith("admin_") | F.data.startswith("fsub_") | F.data.startswith("um_"))
async def unauthorized_admin_callback(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        logger.warning(f"Unauthorized admin access attempt by {call.from_user.id}")
        await call.answer("🚫 ليس لديك صلاحية للوصول إلى لوحة التحكم.", show_alert=True)

# ==========================================
# 14. GLOBAL ERROR HANDLER
# ==========================================
@dp.errors()
async def global_error_handler(event: ErrorEvent):
    logger.error(f"Update: {event.update} caused error: {event.exception}", exc_info=True)
    
    if event.update and event.update.message:
        await event.update.message.answer("⚠️ حدث خطأ غير متوقع.\nيرجى المحاولة مرة أخرى.")
    elif event.update and event.update.callback_query:
        await event.update.callback_query.answer("⚠️ حدث خطأ غير متوقع.", show_alert=True)

# ==========================================
# 15. MAIN FUNCTION & RENDER DUMMY SERVER
# ==========================================
async def handle_ping(request):
    return web.Response(text="Bot is running!")

async def main():
    logger.info("Initializing database...")
    await init_db()
    
    dp.include_router(admin_router)
    dp.include_router(user_router)
    
    logger.info("Starting bot...")
    
    # إعداد خادم ويب وهمي لمنصة Render
    app = web.Application()
    app.router.add_get('/', handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    
    # Render يحدد البورت تلقائياً، وإذا لم يوجد نستخدم 8080
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    logger.info(f"Dummy web server started on port {port}")

    try:
        await dp.start_polling(bot)
    finally:
        logger.info("Shutting down gracefully...")
        await bot.session.close()
        await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped.")
