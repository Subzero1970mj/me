import asyncio
import logging
import sqlite3
from fastapi import FastAPI, Request
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters.command import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

# توکن ربات
API_TOKEN = '8726535822:AAEaMiQ6OQvs-kQ5a9fWyK71FQ9bEZdWFfA'
# آیدی یا نام‌کاربری ادمین جهت دریافت گزارش‌ها
ADMIN_USERNAME = "mj_rahemi"

logging.basicConfig(level=logging.INFO)

bot = Bot(token=API_TOKEN)
dp = Dispatcher()
app = FastAPI()

# ----------------- تنظیمات دیتابیس -----------------
def init_db():
    conn = sqlite3.connect("mashhad_med_library.db")
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_data TEXT,  
            file_name TEXT,    
            file_id TEXT       
        )
    ''')
    
    # جدول ذخیره مشخصات کاربران
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            full_name TEXT,
            username TEXT,
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute("SELECT COUNT(*) FROM files")
    if cursor.fetchone()[0] == 0:
        test_course = "course_notes_1_c1"
        test_name = "چارت علوم پایه پزشکی"
        test_id = "BQACAgQAAxkBAAMVamTrI3ZQahfCzttEjXfy6qQfl9kAApEZAAIKbihTtkvnTNUhT9U9BA"
        cursor.execute(
            "INSERT INTO files (course_data, file_name, file_id) VALUES (?, ?, ?)", 
            (test_course, test_name, test_id)
        )
    conn.commit()
    conn.close()

init_db()

# ----------------- چارت درسی پزشکی -----------------
MEDICAL_COURSES = {
    1: {
        "c1": "مقدمات علوم تشریح",
        "c2": "فیزیولوژی سلول",
        "c3": "بیوشیمی ملکول و سلول",
        "c4": "علوم تشریح اسکلتی عضلانی",
        "c5": "آداب پزشکی ۱",
        "c6": "بیوشیمی دیسیپلین ها",
        "c7": "اصول خدمات سلامت",
        "c8": "روانشناسی سلامت",
        "c9": "زبان انگلیسی عمومی",
        "c10": "تربیت بدنی ۱",
        "c11": "اندیشه اسلامی ۱",
        "c12": "آیین زندگی عرفان عملی اسلام",
        "c13": "ادبیات فارسی",
        "c14": "اندیشه اسلامی ۲"
    },
    2: {
        "c1": "علوم تشریح دستگاه قلب و عروق",
        "c2": "فیزیولوژی قلب",
        "c3": "فیزیولوژی گردش خون",
        "c4": "فیزیولوژی خون",
        "c5": "علوم تشریح دستگاه تنفس",
        "c6": "فیزیولوژی تنفس",
        "c7": "زبان تخصصی پزشکی ۱",
        "c8": "علوم تشریح سر و گردن",
        "c9": "ویروس شناسی پزشکی",
        "c10": "آداب پزشکی ۲",
        "c11": "ژنتیک پزشکی"
    },
    3: {
        "c1": "علوم تشریح دستگاه گوارش",
        "c2": "فیزیولوژی گوارش",
        "c3": "علوم تشریح غدد درون ریز",
        "c4": "فیزیولوژی غدد و تولید مثل",
        "c5": "بیوشیمی هورمونها",
        "c6": "علوم تشریح سیستم ادراری تناسلی",
        "c7": "فیزیولوژی کلیه",
        "c8": "بیوشیمی کلیه",
        "c9": "زبان تخصصی پزشکی ۲",
        "c10": "باکتری شناسی پزشکی",
        "c11": "آداب پزشکی ۳",
        "c12": "کلیات پاتولوژی و آسیب سلولی",
        "c13": "پاتولوژی آماس ترمیم بافتی و اختلالات همودینامیک",
        "c14": "ایمنی شناسی پزشکی"
    },
    4: {
        "c1": "اصول اپیدمیولوژی",
        "c2": "علوم تشریح سیستم اعصاب",
        "c3": "علوم تشریح سیستم حواس ویژه",
        "c4": "فیزیولوژی اعصاب و حواس ویژه",
        "c5": "انگل شناسی",
        "c6": "آداب پزشکی ۴",
        "c7": "قارچ شناسی پزشکی",
        "c8": "فیزیک پزشکی",
        "c9": "مقدمات فارماکولوژی پزشکی",
        "c10": "پاتولوژی اختلالات سیستمی بدن انسان",
        "c11": "پاتولوژی نئوپلازی",
        "c12": "پاتولوژی اختلالات ژنتیک و بیماری های دوره کودکی",
        "c13": "پاتولوژی بیماری های محیطی تغذیه ای و عفونی",
        "c14": "پاتولوژی عملی",
        "c15": "اصول تغذیه پایه",
        "c16": "انقلاب اسلامی ایران",
        "c17": "تفسیر موضوعی قرآن",
        "c18": "فرهنگ و تمدن اسلام و ایران"
    },
    5: {
        "c1": "سمیولوژی (نشانه‌شناسی و معاینات بالینی)",
        "c2": "فارماکولوژی",
        "c3": "پاتولوژی اختصاصی",
        "c4": "کورس بیماری‌های قلب و عروق",
        "c5": "کورس بیماری‌های تنفس",
        "c6": "کورس بیماری‌های گوارش",
        "c7": "کورس بیماری‌های غدد و متابولیسم",
        "c8": "کورس بیماری‌های کلیه",
        "c9": "کورس بیماری‌های روماتولوژی",
        "c10": "کورس بیماری‌های خون"
    }
}

# ----------------- توابع کیبورد -----------------
def get_main_menu_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="📚 بانک جزوات", callback_data="category_notes")
    builder.button(text="📝 نمونه سوالات", callback_data="category_questions")
    builder.button(text="📖 رفرنس‌های معتبر", callback_data="category_references")
    builder.button(text="👨‍💻 ارتباط با ادمین", url="https://t.me/mj_rahemi")
    builder.adjust(2, 1, 1)
    return builder.as_markup()

def get_terms_keyboard(category_prefix):
    builder = InlineKeyboardBuilder()
    for i in range(1, 6):
        builder.button(text=f"ترم {i}", callback_data=f"{category_prefix}_term_{i}")
    builder.button(text="🔙 بازگشت به منوی اصلی", callback_data="back_to_main")
    builder.adjust(2)
    return builder.as_markup()

def get_courses_keyboard(category, term):
    builder = InlineKeyboardBuilder()
    courses = MEDICAL_COURSES.get(int(term), {})
    for course_code, course_name in courses.items():
        builder.button(text=course_name, callback_data=f"course_{category}_{term}_{course_code}")
    builder.button(text="🔙 بازگشت به لیست ترم‌ها", callback_data=f"category_{category}")
    builder.adjust(1)
    return builder.as_markup()

def get_references_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="🦴 آناتومی", callback_data="ref_anatomy")
    builder.button(text="⚙️ فیزیولوژی", callback_data="ref_physiology")
    builder.button(text="🧪 بیوشیمی", callback_data="ref_biochemistry")
    builder.button(text="🔬 بافت‌شناسی", callback_data="ref_histology")
    builder.button(text="👶 جنین‌شناسی", callback_data="ref_embryology")
    builder.button(text="🦠 میکروب‌شناسی", callback_data="ref_microbiology")
    builder.button(text="🛡️ ایمنی‌شناسی", callback_data="ref_immunology")
    builder.button(text="🧬 ژنتیک", callback_data="ref_genetics")
    builder.button(text="🔙 بازگشت به منوی اصلی", callback_data="back_to_main")
    builder.adjust(2)
    return builder.as_markup()

# ----------------- هندلرها -----------------
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    full_name = message.from_user.full_name
    username = f"@{message.from_user.username}" if message.from_user.username else "ندارد"
    
    # ذخیره در دیتابیس محلی
    conn = sqlite3.connect("mashhad_med_library.db")
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR IGNORE INTO users (user_id, full_name, username) VALUES (?, ?, ?)",
        (user_id, full_name, username)
    )
    conn.commit()
    conn.close()
    
    # ارسال پیام به کاربر
    welcome_text = (
        "🏛 <b>کتابخانه دیجیتال پزشکی مشهد</b>\n"
        "➖➖➖➖➖➖➖➖➖➖➖➖\n"
        "👨‍⚕️ <i>مرجع تخصصی مقطع فیزیوپاتولوژی و علوم پایه</i>\n\n"
        "💠 همکار عزیز، به ربات اختصاصی جزوات و رفرنس‌ها خوش آمدید.\n\n"
        "🔹 <b>امکانات ربات:</b>\n"
        "▫️ دسترسی سریع به جزوات اساتید\n"
        "▫️ دانلود رفرنس‌های اصلی\n"
        "▫️ آرشیو جامع نمونه سوالات\n\n"
        "👇 جهت شروع، بخش مورد نظر خود را از منوی زیر انتخاب کنید:"
    )
    await message.answer(text=welcome_text, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")

@dp.callback_query(F.data == "category_notes")
async def show_notes_terms(callback: types.CallbackQuery):
    await callback.message.edit_text("📚 <b>بخش جزوات</b>\n\nلطفاً ترم تحصیلی مورد نظر خود را انتخاب کنید:", reply_markup=get_terms_keyboard("notes"), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "category_questions")
async def show_questions_terms(callback: types.CallbackQuery):
    await callback.message.edit_text("📝 <b>بخش نمونه سوالات</b>\n\nلطفاً ترم تحصیلی مورد نظر خود را انتخاب کنید:", reply_markup=get_terms_keyboard("questions"), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data.startswith("notes_term_") | F.data.startswith("questions_term_"))
async def show_courses_for_term(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    category, term = parts[0], parts[2]
    cat_name = "جزوات" if category == "notes" else "نمونه سوالات"
    await callback.message.edit_text(f"📂 بخش {cat_name} ⬅️ <b>ترم {term}</b>\n\nلطفاً درس مورد نظر را انتخاب کنید:", reply_markup=get_courses_keyboard(category, term), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "category_references")
async def show_references(callback: types.CallbackQuery):
    await callback.message.edit_text("📖 <b>بخش رفرنس‌های علوم پایه</b>\n\nلطفاً درس مورد نظر خود را انتخاب کنید:", reply_markup=get_references_keyboard(), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "back_to_main")
async def back_to_main_menu(callback: types.CallbackQuery):
    welcome_text = (
        "🏛 <b>کتابخانه دیجیتال پزشکی مشهد</b>\n"
        "➖➖➖➖➖➖➖➖➖➖➖➖\n"
        "👨‍⚕️ <i>مرجع تخصصی مقطع فیزیوپاتولوژی و علوم پایه</i>\n\n"
        "💠 همکار عزیز، به ربات اختصاصی جزوات و رفرنس‌ها خوش آمدید.\n\n"
        "🔹 <b>امکانات ربات:</b>\n"
        "▫️ دسترسی سریع به جزوات اساتید\n"
        "▫️ دانلود رفرنس‌های اصلی\n"
        "▫️ آرشیو جامع نمونه سوالات\n\n"
        "👇 جهت شروع، بخش مورد نظر خود را از منوی زیر انتخاب کنید:"
    )
    await callback.message.edit_text(text=welcome_text, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data.startswith("course_"))
async def send_course_files(callback: types.CallbackQuery):
    clicked_data = callback.data 
    conn = sqlite3.connect("mashhad_med_library.db")
    cursor = conn.cursor()
    cursor.execute("SELECT file_name, file_id FROM files WHERE course_data = ?", (clicked_data,))
    files = cursor.fetchall()
    conn.close()
    
    if not files:
        await callback.message.answer("هنوز فایلی برای این درس آپلود نشده است. ⏳")
    else:
        await callback.message.answer("در حال ارسال فایل‌ها... 📥")
        for f in files:
            await bot.send_document(chat_id=callback.message.chat.id, document=f[1], caption=f[0])
    await callback.answer()

@dp.message(F.document)
async def get_file_id(message: types.Message):
    if message.from_user.username == ADMIN_USERNAME:
        await message.reply(f"📥 <b>آیدی فایل شما استخراج شد:</b>\n\n<code>{message.document.file_id}</code>", parse_mode="HTML")
    else:
        await message.answer("⛔ شما دسترسی لازم برای آپلود فایل را ندارید.")

# ----------------- نقطه ورود سرورلس (FastAPI Webhook) -----------------
@app.post("/webhook")
async def webhook(request: Request):
    update = await request.json()
    telegram_update = types.Update(**update)
    await dp.feed_update(bot, telegram_update)
    return {"status": "ok"}

@app.get("/")
async def root():
    return {"status": "online", "bot": "MUMS Med Library Serverless Bot"}