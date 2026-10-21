import os
import io
import json
import time
import re
import telebot
from telebot import apihelper
from telebot.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from flask import Flask, request
from groq import Groq

# تلاش برای ایمپورت ردیس (اگر نصب نبود برنامه کرش نکند)
try:
    import redis
except ImportError:
    redis = None

# ----------------- تنظیمات اصلی و متغیرها -----------------
# توکن شما به عنوان مقدار پیش‌فرض قرار داده شد تا بدون تنظیمات اضافی هم کار کند
TOKEN = os.environ.get('BOT_TOKEN', '8824113178:AAEndsNXEfwYKyImqzqGnI5Lo2BVYsSrRTs')
GROQ_API_KEY = os.environ.get('GROQ_API_KEY', 'کلید_گروک_خود_را_اینجا_بگذارید')
REDIS_URL = os.environ.get('REDIS_URL', '')

# 🌐 اگر روی ویندوز خودتان تست می‌کنید و فیلترشکن دارید، خط زیر را از کامنت خارج کنید:
# apihelper.proxy = {'http': 'http://127.0.0.1:10808', 'https': 'http://127.0.0.1:10808'}

bot = telebot.TeleBot(TOKEN, threaded=False)
app = Flask(__name__)

# اتصال ایمن به دیتابیس Redis (در صورت عدم وجود، استفاده از حافظه موقت)
r = None
if REDIS_URL and redis:
    try:
        r = redis.from_url(REDIS_URL, decode_responses=True)
        r.ping()
        print("✅ متصل به دیتابیس ابری Redis")
    except Exception as e:
        print(f"⚠️ خطا در اتصال به Redis (استفاده از حافظه موقت): {e}")
        r = None
else:
    print("ℹ️ دیتابیس Redis تنظیم نشده است. ربات از حافظه موقت (RAM) استفاده می‌کند.")

# حافظه موقت پشتیبان (برای زمانی که Redis تنظیم نشده است)
LOCAL_MEM = {}

OWNER_ID = 378079602
ADMIN_CHAT_IDS = [378079602, 123456789, 987654321]
QUIZ_MOMS_LINK = "https://t.me/quiz_mums402"

client = None
if GROQ_API_KEY and GROQ_API_KEY != "کلید_گروک_خود_را_اینجا_بگذارید":
    try:
        client = Groq(api_key=GROQ_API_KEY)
    except Exception as e:
        print(f"⚠️ خطا در راه‌اندازی Groq: {e}")

# ----------------- کلاس هوشمند مدیریت وضعیت (سازگار با Redis و RAM) -----------------
class SmartDict:
    def __init__(self, prefix):
        self.key = f"bot_state:{prefix}"
        if self.key not in LOCAL_MEM:
            LOCAL_MEM[self.key] = {}

    def get(self, k, default=None):
        k_str = str(k)
        if r:
            try:
                val = r.hget(self.key, k_str)
                return json.loads(val) if val is not None else default
            except: pass
        return LOCAL_MEM[self.key].get(k_str, default)

    def __getitem__(self, k):
        val = self.get(k)
        if val is None: raise KeyError(k)
        return val

    def __setitem__(self, k, v):
        k_str = str(k)
        if r:
            try:
                if v is None: r.hdel(self.key, k_str)
                else: r.hset(self.key, k_str, json.dumps(v, ensure_ascii=False))
                return
            except: pass
        if v is None: LOCAL_MEM[self.key].pop(k_str, None)
        else: LOCAL_MEM[self.key][k_str] = v

    def __contains__(self, k):
        k_str = str(k)
        if r:
            try: return r.hexists(self.key, k_str)
            except: pass
        return k_str in LOCAL_MEM[self.key]

    def pop(self, k, default=None):
        k_str = str(k)
        val = self.get(k_str, default)
        if r:
            try: r.hdel(self.key, k_str)
            except: pass
        LOCAL_MEM[self.key].pop(k_str, None)
        return val

user_quizzes_text = SmartDict("user_quizzes_text")
sent_messages_logs = SmartDict("sent_messages_logs")
bot_mode = SmartDict("bot_mode")
bot_target = SmartDict("bot_target")
action_state = SmartDict("action_state")
temp_target_data = SmartDict("temp_target_data")
opening_message = SmartDict("opening_message")
last_quiz_dest = SmartDict("last_quiz_dest")
failed_quizzes_memory = SmartDict("failed_quizzes_memory")
direct_msg_target = SmartDict("direct_msg_target")
selected_ai_prompt_type = SmartDict("selected_ai_prompt_type")
cancel_operation = SmartDict("cancel_operation")
direct_msg_basket = SmartDict("direct_msg_basket")
direct_msg_status = SmartDict("direct_msg_status")

# ----------------- توابع پایگاه داده -----------------
def db_get(key, default):
    if r:
        try:
            data = r.get(key)
            if data: return json.loads(data)
        except: pass
    return LOCAL_MEM.get(key, default)

def db_set(key, data):
    if r:
        try:
            r.set(key, json.dumps(data, ensure_ascii=False))
            return
        except: pass
    LOCAL_MEM[key] = data

def load_settings():
    default_settings = {
        "open_template": "📚 **کوییزهای {name}** 🎯",
        "close_text": "🏁 **پایان کوییزهای این درس!**\nموفق باشید، تا امتحان و کوییزهای بعدی می‌خوابم 😴",
        "close_gif": "https://media.giphy.com/media/m3ZpIjWDMBxT6B3r1O/giphy.gif"
    }
    saved = db_get("db:settings", {})
    default_settings.update(saved)
    return default_settings

def save_settings(data): db_set("db:settings", data)
def load_polls(): return db_get("db:polls", {})
def save_polls(data): db_set("db:polls", data)
def load_topics(): return db_get("db:topics", {})
def save_topics(data): db_set("db:topics", data)
def load_indexes(): return db_get("db:indexes", {})
def save_indexes(data): db_set("db:indexes", data)

def save_user_silent(user):
    if user.id in ADMIN_CHAT_IDS: return
    user_info = f"ID: {user.id} | Name: {user.first_name or ''} | Username: @{user.username or ''}"
    if r:
        try:
            r.hset("db:users", str(user.id), user_info)
            return
        except: pass
    users = LOCAL_MEM.get("db:users", {})
    users[str(user.id)] = user_info
    LOCAL_MEM["db:users"] = users

def get_all_users():
    if r:
        try: return list(r.hvals("db:users"))
        except: pass
    return list(LOCAL_MEM.get("db:users", {}).values())

def log_message_id(chat_id, message_id):
    logs = sent_messages_logs.get(chat_id, [])
    logs.append(message_id)
    sent_messages_logs[chat_id] = logs[-100:]

def append_quiz_text(chat_id, text):
    lst = user_quizzes_text.get(chat_id, [])
    lst.append(text)
    user_quizzes_text[chat_id] = lst

def save_topic_index_link(chat_id, thread_id, title, link):
    indexes = load_indexes()
    clean_chat = str(chat_id).replace("-100", "").replace("@", "").strip().lower()
    clean_thread = str(thread_id).strip()
    key = f"{clean_chat}_{clean_thread}"
    if key not in indexes:
        indexes[key] = []
    indexes[key].append({"title": title, "link": link})
    save_indexes(indexes)

def send_auto_hyperlinks_index(target_chat, thread_id):
    indexes = load_indexes()
    clean_chat = str(target_chat).replace("-100", "").replace("@", "").strip().lower()
    clean_thread = str(thread_id).strip()
    key = f"{clean_chat}_{clean_thread}"
    
    items = indexes.get(key, [])
    if not items: return
        
    lines = []
    for itm in items:
        t = itm['title'].replace('[', '').replace(']', '').replace('*', '').replace('_', '').replace('`', '')
        lines.append(f"▫️ [{t}]({itm['link']})")
        
    final_text = "📌 **دسترسی سریع به کوئیزهای این تاپیک:**\n\n" + "\n\n".join(lines)
    try:
        msg_kwargs = {'chat_id': target_chat, 'text': final_text, 'parse_mode': 'Markdown', 'disable_web_page_preview': True}
        if thread_id and str(thread_id) != "None":
            msg_kwargs['message_thread_id'] = thread_id
        bot.send_message(**msg_kwargs)
        indexes[key] = []
        save_indexes(indexes)
    except Exception as e:
        print(f"⚠️ خطای ارسال خودکار هایپرلینک‌ها: {e}")

# ----------------- ثبت آپدیت کوییزها بصورت لایو -----------------
@bot.poll_handler(func=lambda poll: True)
def handle_poll_update(poll):
    polls_db = load_polls()
    poll_id = str(poll.id)
    if poll_id in polls_db:
        polls_db[poll_id]['total_voter_count'] = poll.total_voter_count
        correct_idx = polls_db[poll_id]['correct_option_id']
        try:
            polls_db[poll_id]['correct_voter_count'] = poll.options[correct_idx].voter_count
            save_polls(polls_db)
        except: pass

def fix_persian_spelling(text):
    if not text: return text
    fixes = {
        r'\bاختاال\b': 'اختلال', r'\bاختاالت\b': 'اختلالات', r'\bاختاالی\b': 'اختلالی',
        r'\bمبتاا\b': 'مبتلا', r'\bاحتماا\b': 'احتمال', r'\bاحتماال\b': 'احتمالاً',
        r'\bاحتماالت\b': 'احتمالات', r'\bکاماا\b': 'کاملاً', r'\bاصاا\b': 'اصلاً',
        r'\bمعمووا\b': 'معمولاً', r'\bمعموول\b': 'معمول', r'\bفعاا\b': 'فعال',
        r'\bفعاالنه\b': 'فعالانه', r'\bفعاالیت\b': 'فعالیت', r'\bعاامت\b': 'علامت',
        r'\bعاائم\b': 'علائم', r'\bباینی\b': 'بالینی', r'\bپاتواوژی\b': 'پاتولوژی',
        r'\bفیزیواوژی\b': 'فیزیولوژی', r'\bهموایز\b': 'همولیز', r'\bکواژن\b': 'کلاژن',
        r'\bپاسما\b': 'پلاسما', r'\bپاسمید\b': 'پلاسمید', r'\bپاتکت\b': 'پلاکت',
        r'\bپاتکت‌ها\b': 'پلاکت‌ها', r'\bاسکواوز\b': 'اسکلروز', r'\bامبووی\b': 'آمبولی',
        r'\bترومبووز\b': 'ترومبوز', r'\bانوواسیون\b': 'اوولاسیون',
    }
    for pattern, replacement in fixes.items(): text = re.sub(pattern, replacement, text)
    return text

# ----------------- پرامپت‌های استاندارد -----------------
CLINICAL_PROMPT = (
    "[تعداد سوالات مورد نیاز: {اینجا عدد بگذارید}]\n\n"
    "شما یک استاد برجسته و طراح ارشد آزمون‌های بالینی پزشکی هستید. وظیفه شما طراحی دقیق سوالات چهارگزینه‌ای بالینی (Case-based MCQs) در سطح پیشرفته برای دانشجویان پزشکی است.\n\n"
    "دستورالعمل‌ها و استانداردهای طراحی سوال (بسیار حیاتی):\n"
    "۱. خروجی و قابلیت کپی درجا: کل خروجی خود را منحصراً داخل یک بلوک کد (Code Block با سه بک‌تیک) قرار بده تا به صورت یکجا قابل کپی باشد. مطلقاً هیچ متن، توضیح، مقدمه یا موخره‌ای خارج از بلوک کد ننویس.\n"
    "۲. سطح علمی و تمرکز بر نکات امتحانی (High-Yield): فقط از نکات کلیدی، پرتکرار امتحانی و کاربردی در طب بالینی سوال طرح کن.\n"
    "۳. تفکر چندمرحله‌ای و کیس‌محور: صورت سوال باید یک سناریوی بالینی واقعی باشد. طول صورت سوال حداکثر ۲۵۰ کاراکتر باشد.\n"
    "۴. گزینه‌های چالشی و استاندارد: ۴ گزینه منطقی طراحی کن. طول هر گزینه حداکثر ۸۰ کاراکتر باشد.\n"
    "۵. نگارش اصطلاحات و داروها: نام داروها را به دو زبان (فارسی و انگلیسی در پرانتز) بنویس.\n"
    "۶. وفاداری به منبع: سوالات بر مبنای متن ارسالی باشند؛ بدون عباراتی مانند «طبق متن».\n"
    "۷. عدم استفاده از فرمت بولد: هیچ متنی را ستاره‌دار یا بولد (**) نکن.\n"
    "۸. دستور خط فارسی: املای دقیق کلمات را رعایت کن.\n"
    "۹. ممنوعیت تولید رفرنس: از علائم ارجاع‌دهی استفاده نکن.\n"
    "۱۰. گزینه‌های صحیح متوازن بین ۱ تا ۴ توزیع شوند.\n\n"
    "الگوی دقیق خروجی برای هر سوال:\n"
    "#Q [صورت سوال یا سناریوی بالینی]\n"
    "[گزینه اول]\n"
    "[گزینه دوم]\n"
    "[گزینه سوم]\n"
    "[گزینه چهارم]\n"
    "[شماره گزینه صحیح به صورت یک عدد تنها از 1 تا 4]\n"
    "#HINT نکته: [تحلیل استدلالی و نکته کلیدی]"
)

LEARNING_PROMPT = (
    "[تعداد سوالات مورد نیاز: {اینجا عدد بگذارید}]\n\n"
    "شما یک استاد مسلط به آموزش پزشکی و تکنیک یادگیری فعال (Active Recall) هستید. وظیفه شما استخراج مفاهیم بنیادین و نکات امتحانی از متن برای دانشجویان پزشکی است.\n\n"
    "دستورالعمل‌ها:\n"
    "۱. کل خروجی را منحصراً داخل یک بلوک کد (Code Block با سه بک‌تیک) قرار بده.\n"
    "۲. سوالات را از اصول پاتوفیزیولوژی، تظاهرات تیپیک و عوارض داروها طراحی کن.\n"
    "۳. طول صورت سوال حداکثر ۲۵۰ کاراکتر و هر گزینه حداکثر ۸۰ کاراکتر باشد.\n"
    "۴. هیچ متنی را بولد (**) نکن و از علائم رفرنس‌دهی استفاده نکن.\n\n"
    "الگوی دقیق خروجی برای هر سوال:\n"
    "#Q [صورت سوال مفهومی و مقایسه‌ای]\n"
    "[گزینه اول]\n"
    "[گزینه دوم]\n"
    "[گزینه سوم]\n"
    "[گزینه چهارم]\n"
    "[شماره گزینه صحیح به صورت یک عدد تنها از 1 تا 4]\n"
    "#HINT نکته: [خلاصه مفهومی و علت درستی پاسخ]"
)

FORMATTER_PROMPT = (
    "شما یک دستیار هوشمند برای مرتب‌سازی و اصلاح قالب سوالات چهارگزینه‌ای هستید.\n"
    "متن داده شده را بدون تغییر علمی به قالب استاندارد زیر در داخل یک بلوک کد (سه بک‌تیک) تبدیل کنید:\n"
    "#Q [متن دقیق صورت سوال]\n"
    "[متن گزینه اول]\n"
    "[متن گزینه دوم]\n"
    "[متن گزینه سوم]\n"
    "[متن گزینه چهارم]\n"
    "[شماره گزینه صحیح از 1 تا 4]\n"
    "#HINT نکته: [توضیح در صورت وجود]"
)

# ----------------- کیبوردها -----------------
def member_keyboard(is_admin=False):
    markup = ReplyKeyboardMarkup(resize_keyboard=True, row_width=2, is_persistent=True)
    markup.add(KeyboardButton("🛠 ساخت کوییز (تست در پی‌وی)"))
    if is_admin: markup.add(KeyboardButton("📣 تنظیم مقصد (انتخاب از تاپیک‌ها)"))
    markup.add(KeyboardButton("📢 کانال کوییز مامز"), KeyboardButton("💡 راهنمای ساخت"))
    markup.add(KeyboardButton("🤖 دریافت پرامپت‌های هوش مصنوعی"), KeyboardButton("🔄 ری‌استارت ربات"))
    if is_admin: markup.add(KeyboardButton("👨‍💻 پنل ادمین"))
    return markup

def admin_keyboard(is_owner=False):
    markup = ReplyKeyboardMarkup(resize_keyboard=True, row_width=2, is_persistent=True)
    markup.add(KeyboardButton("🤖 تبدیل متن به کوییز (AI)"), KeyboardButton("✨ اصلاح فرمت متن خام (AI)"))
    markup.add(KeyboardButton("💬 ارسال پیام مستقیم به تاپیک"), KeyboardButton("📦 دریافت پکیج متنی کوییزها"))
    markup.add(KeyboardButton("⚙️ تنظیمات پیام‌ها و گیف"), KeyboardButton("🧹 پاکسازی و خلوت کردن چت"))
    markup.add(KeyboardButton("🔄 ری‌استارت کامل حافظه"), KeyboardButton("📚 راهنمای جامع ادمین‌ها"))
    if is_owner: markup.add(KeyboardButton("👥 آمار و لیست کاربران"))
    markup.add(KeyboardButton("🔙 بازگشت به منوی اصلی"))
    return markup

def main_inline_menu(is_admin=False):
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(InlineKeyboardButton("🛠 ساخت کوییز در پی‌وی", callback_data="btn_make_pv"))
    if is_admin: markup.add(InlineKeyboardButton("📣 تنظیم مقصد تاپیک", callback_data="btn_set_topic"))
    markup.add(
        InlineKeyboardButton("🤖 پرامپت‌ها", callback_data="btn_get_prompts"),
        InlineKeyboardButton("📢 کانال مامز", url=QUIZ_MOMS_LINK)
    )
    return markup

def cancel_markup():
    markup = ReplyKeyboardMarkup(resize_keyboard=True, row_width=1)
    markup.add(KeyboardButton("🔙 انصراف"))
    return markup

def basket_markup():
    markup = ReplyKeyboardMarkup(resize_keyboard=True, row_width=1)
    markup.add(KeyboardButton("📤 ارسال همه به تاپیک (آلبوم)"))
    markup.add(KeyboardButton("🔙 انصراف"))
    return markup

def convert_digits_to_english(text):
    if not text: return ""
    return text.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹', '0123456789'))

def parse_telegram_link(text):
    text = text.strip()
    chat_id, thread_id = None, None
    if text.startswith("https://t.me/"):
        parts = text.replace("https://t.me/", "").split("/")
        if parts[0] == "c" and len(parts) > 1:
            chat_id = int("-100" + parts[1])
            if len(parts) > 2 and parts[2].isdigit(): thread_id = int(parts[2])
        else:
            chat_id = "@" + parts[0]
            if len(parts) > 1 and parts[1].isdigit(): thread_id = int(parts[1])
    elif text.startswith("@") or text.startswith("-100"):
        chat_id = text
    return chat_id, thread_id

def generate_message_link(target_chat_id, message_id, thread_id=None):
    target_str = str(target_chat_id)
    if target_str.startswith("-100"):
        clean_id = target_str.replace("-100", "")
        if thread_id: return f"https://t.me/c/{clean_id}/{thread_id}/{message_id}"
        return f"https://t.me/c/{clean_id}/{message_id}"
    elif target_str.startswith("@"):
        clean_username = target_str.replace("@", "")
        if thread_id: return f"https://t.me/{clean_username}/{thread_id}/{message_id}"
        return f"https://t.me/{clean_username}/{message_id}"
    return f"شناسه پیام: {message_id}"

def instant_cancellable_sleep(chat_id, duration):
    start_time = time.time()
    while time.time() - start_time < duration:
        if cancel_operation.get(chat_id): return False
        time.sleep(0.2)
    return not cancel_operation.get(chat_id)

def flush_direct_basket(chat_id, dest):
    basket = direct_msg_basket.get(chat_id, [])
    if not basket: return False

    photos_videos, documents, audios, others = [], [], [], []
    for item in basket:
        m_type, f_id, cap = item.get('type'), item.get('file_id'), item.get('caption')
        if m_type == 'photo': photos_videos.append(telebot.types.InputMediaPhoto(f_id, caption=cap))
        elif m_type == 'video': photos_videos.append(telebot.types.InputMediaVideo(f_id, caption=cap))
        elif m_type == 'document': documents.append(telebot.types.InputMediaDocument(f_id, caption=cap))
        elif m_type == 'audio': audios.append(telebot.types.InputMediaAudio(f_id, caption=cap))
        else: others.append(item.get('message_id'))

    def send_chunk(media_list):
        for i in range(0, len(media_list), 10):
            chunk = media_list[i:i+10]
            if len(chunk) == 1:
                itm = chunk[0]
                if isinstance(itm, telebot.types.InputMediaDocument): bot.send_document(dest['chat'], itm.media, caption=itm.caption, message_thread_id=dest['thread'])
                elif isinstance(itm, telebot.types.InputMediaPhoto): bot.send_photo(dest['chat'], itm.media, caption=itm.caption, message_thread_id=dest['thread'])
                elif isinstance(itm, telebot.types.InputMediaVideo): bot.send_video(dest['chat'], itm.media, caption=itm.caption, message_thread_id=dest['thread'])
                elif isinstance(itm, telebot.types.InputMediaAudio): bot.send_audio(dest['chat'], itm.media, caption=itm.caption, message_thread_id=dest['thread'])
            else:
                bot.send_media_group(dest['chat'], chunk, message_thread_id=dest['thread'])

    if photos_videos: send_chunk(photos_videos)
    if documents: send_chunk(documents)
    if audios: send_chunk(audios)
    for msg_id in others:
        bot.copy_message(chat_id=dest['chat'], from_chat_id=chat_id, message_id=msg_id, message_thread_id=dest['thread'])
    return True

# ----------------- موتور ساخت و ارسال کوییز -----------------
def parse_and_create_polls(chat_id, text, message_obj, target_chat_id=None, thread_id=None):
    if not target_chat_id: target_chat_id = chat_id
    cancel_operation[chat_id] = False  
    if not text: return
        
    try:
        text = re.sub(r'```[a-zA-Z]*\n?', '', text)
        text = text.replace('```', '')
        text = re.sub(r'(?i)\*?#\s*q\*?\.?\s*', '#Q ', text)
        text = re.sub(r'\[?\s*cite\s*[:;]\s*\d+\s*\]?', '', text, flags=re.IGNORECASE)
        text = fix_persian_spelling(text)
    except Exception as e:
        bot.send_message(chat_id, f"⚠️ خطای پردازش اولیه متن: {e}")
        return
        
    raw_quizzes = re.split(r'#Q', text)
    success_count, failed_quizzes, failed_blocks = 0, [], []
    
    open_text = opening_message.pop(chat_id, None)
    if open_text:
        try:
            msg_kwargs = {'chat_id': target_chat_id, 'text': open_text, 'parse_mode': 'Markdown'}
            if thread_id: msg_kwargs['message_thread_id'] = thread_id
            open_msg_obj = bot.send_message(**msg_kwargs)
            if target_chat_id == chat_id: 
                log_message_id(chat_id, open_msg_obj.message_id)
            else:
                link = generate_message_link(target_chat_id, open_msg_obj.message_id, thread_id)
                clean_text = open_text.replace('[', '').replace(']', '').replace('*', '').replace('_', '').replace('`', '')
                clean_text = re.sub(r'[\U00010000-\U0010ffff]', '', clean_text).strip()
                short_text = clean_text[:60] if clean_text else "پیام آغازین"
                save_topic_index_link(target_chat_id, thread_id, short_text, link)

                bot.send_message(chat_id, f"🔗 **پیام آغازین با موفقیت در تاپیک قرار گرفت:**\n[{short_text}]({link})", parse_mode="Markdown", disable_web_page_preview=True)
            if not instant_cancellable_sleep(chat_id, 1.5):
                bot.send_message(chat_id, "🛑 **عملیات لغو شد!**", parse_mode="Markdown")
                return
        except Exception as e: bot.send_message(chat_id, f"⚠️ خطا در پیام آغازین: {e}")

    BATCH_SIZE = 10      
    BATCH_PAUSE = 4.0  
    ITEM_PAUSE = 1.2    

    cancel_markup_btn = InlineKeyboardMarkup()
    cancel_markup_btn.add(InlineKeyboardButton("❌ لغو عملیات ارسال", callback_data="cancel_send"))
    status_msg = bot.send_message(chat_id, "⏳ **در حال استخراج و ارسال کوییزها...**", reply_markup=cancel_markup_btn, parse_mode="Markdown")

    polls_db = load_polls()

    for q_block in raw_quizzes:
        if cancel_operation.get(chat_id): break
        q_block = q_block.strip()
        if not q_block: continue

        lines = [l.strip() for l in q_block.split('\n') if l.strip()]
        
        explanation = None
        hint_start = -1
        for idx in range(len(lines)):
            if lines[idx].startswith("#HINT") or lines[idx].startswith("نکته:") or "#HINT" in lines[idx]:
                hint_start = idx
                break
                
        if hint_start != -1:
            explanation_text = "\n".join(lines[hint_start:])
            explanation_text = re.sub(r'#HINT|نکته:', '', explanation_text).strip()
            explanation = explanation_text[:200]
            lines = lines[:hint_start] 

        if len(lines) < 5: 
            failed_blocks.append(q_block)
            failed_quizzes.append(f"❌ سوال:\n«{lines[0][:30] if lines else ''}...»\nعلت: خطوط نامعتبر.")
            continue 

        correct_idx = -1
        options_end_idx = len(lines)
        
        for i in range(len(lines)-1, max(0, len(lines)-4), -1):
            line_eng = convert_digits_to_english(lines[i])
            if re.fullmatch(r'\s*[1-4]\s*', line_eng):
                correct_idx = int(line_eng.strip()) - 1
                options_end_idx = i
                break
            if re.search(r'(گزینه|پاسخ|صحیح|جواب)', line_eng) and re.search(r'\b[1-4]\b', line_eng):
                correct_idx = int(re.search(r'\b[1-4]\b', line_eng).group()) - 1
                options_end_idx = i
                break

        if correct_idx == -1:
            failed_blocks.append(q_block)
            failed_quizzes.append(f"❌ سوال:\n«{lines[0][:30]}...»\nعلت: یافت نشدن جواب صحیح.")
            continue
            
        options_start_idx = options_end_idx - 4
        if options_start_idx <= 0:
            failed_blocks.append(q_block)
            failed_quizzes.append(f"❌ سوال:\n«{lines[0][:30]}...»\nعلت: تداخل متن با گزینه‌ها.")
            continue
            
        raw_options = lines[options_start_idx : options_end_idx]
        question = "\n".join(lines[0 : options_start_idx]).strip()

        clean_options = []
        for opt in raw_options:
            opt_clean = re.sub(r'^([1-4۱-۴]|الف|ب|ج|د|[a-dA-D])[\.\)\-\:\s]+\s*', '', opt.strip()).strip()
            clean_options.append(opt_clean if opt_clean else opt)

        clean_options = clean_options[:10] 
        
        if len(clean_options) >= 2 and (0 <= correct_idx < len(clean_options)):
            safe_options = [opt[:95] + "..." if len(opt) > 98 else opt for opt in clean_options]
            safe_question = question[:290] + "..." if len(question) > 295 else question
            
            kwargs = {
                'chat_id': target_chat_id, 
                'question': f"❓ {safe_question}", 
                'options': safe_options, 
                'type': 'quiz', 
                'correct_option_id': correct_idx, 
                'is_anonymous': True
            }
            if explanation: kwargs['explanation'] = explanation
            if thread_id: kwargs['message_thread_id'] = thread_id
            
            poll_sent = False
            retries = 0
            max_retries = 2
            
            while not poll_sent and retries < max_retries:
                if cancel_operation.get(chat_id): break 
                try:
                    poll_msg = bot.send_poll(**kwargs)
                    if target_chat_id == chat_id: log_message_id(chat_id, poll_msg.message_id)
                    success_count += 1
                    poll_sent = True
                    
                    polls_db[str(poll_msg.poll.id)] = {
                        'chat_id': str(target_chat_id),
                        'thread_id': str(thread_id) if thread_id else "None",
                        'question': safe_question,
                        'correct_option_id': correct_idx,
                        'total_voter_count': 0,
                        'correct_voter_count': 0,
                        'timestamp': time.time()
                    }
                    
                    if success_count % BATCH_SIZE == 0:
                        if not instant_cancellable_sleep(chat_id, BATCH_PAUSE): break
                    else:
                        if not instant_cancellable_sleep(chat_id, ITEM_PAUSE): break
                        
                except Exception as e:
                    error_msg = str(e).lower()
                    if "retry after" in error_msg or "too many requests" in error_msg:
                        match = re.search(r'retry after (\d+)', error_msg)
                        wait_time = min(int(match.group(1)) + 1, 10) if match else 5
                        if not instant_cancellable_sleep(chat_id, wait_time): break
                        retries += 1
                    elif "chat not found" in error_msg:
                        try: bot.delete_message(chat_id, status_msg.message_id)
                        except: pass
                        return bot.reply_to(message_obj, f"❌ **خطا:** ربات در مقصد `{target_chat_id}` ادمین نیست!")
                    elif "message thread not found" in error_msg:
                        try: bot.delete_message(chat_id, status_msg.message_id)
                        except: pass
                        return bot.reply_to(message_obj, f"❌ **خطا:** تاپیک پیدا نشد!")
                    else:
                        failed_blocks.append(q_block)
                        failed_quizzes.append(f"❌ سوال:\n«{question[:30]}...»\nعلت خطا: {e}")
                        break 
            
            if not poll_sent and retries >= max_retries and not cancel_operation.get(chat_id):
                failed_blocks.append(q_block)
                failed_quizzes.append(f"❌ سوال:\n«{question[:30]}...»\nخطا: محدودیت سرور تلگرام")
        else:
            failed_blocks.append(q_block)
            failed_quizzes.append(f"❌ سوال:\n«{question[:30]}...»\nعلت: نامعتبر بودن گزینه‌ها.")

    save_polls(polls_db)

    if cancel_operation.get(chat_id):
        try: bot.edit_message_text(f"🛑 **عملیات فوراً متوقف شد!**\nتعداد `{success_count}` کوییز ارسال شد.", chat_id=chat_id, message_id=status_msg.message_id, parse_mode="Markdown")
        except: pass
        cancel_operation[chat_id] = False
        return
    else:
        try: bot.delete_message(chat_id, status_msg.message_id)
        except: pass

    if failed_blocks: failed_quizzes_memory[chat_id] = {'text': "#Q\n" + "\n#Q\n".join(failed_blocks), 'target': target_chat_id, 'thread': thread_id}
    else: failed_quizzes_memory.pop(chat_id, None)

    if success_count > 0:
        last_quiz_dest[chat_id] = {'target': target_chat_id, 'thread': thread_id}
        dest = f"کانال/تاپیک هدف" if target_chat_id != chat_id else "همین چت (پی‌وی)"
        
        markup = InlineKeyboardMarkup(row_width=1)
        markup.add(InlineKeyboardButton("📝 پیام آغازین استاد/جزوه بعدی (سریع)", callback_data="add_open_msg_keep_topic"))
        markup.add(InlineKeyboardButton("🏁 پایان کورس (پیام پایانی + ارسال خودکار هایپرلینک‌ها 🚀)", callback_data="send_default_closing"))
        markup.add(
            InlineKeyboardButton("✍️ پیام پایانی دستی (تک فایل با دکمه آمار)", callback_data="send_custom_closing"),
            InlineKeyboardButton("⏩ ادامه بدون پیام پایانی", callback_data="skip_closing_now")
        )
        
        msg_text = (f"⚡️ **ارسال با موفقیت کامل شد!**\n🎉 تعداد `{success_count}` کوییز ارسال شد به: **{dest}**\n\n"
                    f"🎯 **ربات همچنان روی این تاپیک قفل است!**\n📚 اگر کوئیزهای مبحث بعدی را دارید پیام آغازین را بنویسید، یا برای پایان کار روی «پایان کورس» کلیک کنید.")
        bot.send_message(chat_id, msg_text, reply_markup=markup, parse_mode="Markdown")
        
    if failed_quizzes: bot.send_message(chat_id, "⚠ **گزارش خطاهای ارسال:**\n\n" + "\n\n".join(failed_quizzes)[:3900] + "\n\n🔄 برای ارسال مجدد سوالات جامانده، `/retry` را بفرستید.")
    if success_count == 0 and not failed_quizzes: bot.reply_to(message_obj, "⚠️ هیچ کوییزی ساخته نشد. لطفاً ساختار خروجی را بررسی کنید.")

def prompt_opening_msg(chat_id):
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        InlineKeyboardButton("📝 نوشتن پیام آغازین (سریع)", callback_data="add_open_msg"),
        InlineKeyboardButton("⏭ بدون پیام آغازین (شروع)", callback_data="skip_open_msg"),
        InlineKeyboardButton("🔙 انصراف", callback_data="cancel_state")
    )
    bot.send_message(chat_id, "📌 **آیا می‌خواهید قبل از شروع کوییزها، یک پیام آغازین ارسال شود؟**", reply_markup=markup, parse_mode="Markdown")

def send_admin_manual(chat_id):
    p1 = (
        "📖 **راهنمای جامع ادمین‌های ربات (بخش ۱ از ۳)**\n\n"
        "🎯 **۱. ساخت و ارسال کوئیز:**\n"
        "• متن ارسالی یا فایل `.txt` باید طبق الگوی استاندارد باشد: صورت سوال با `#Q`، ۴ خط گزینه، یک خط عدد پاسخ صحیح (1 تا 4) و نهایتاً `#HINT` برای پاسخ تشریحی.\n"
        "• برای ارسال به گروه‌ها/کانال‌ها، ابتدا از منو روی «📣 تنظیم مقصد» بزنید."
    )
    bot.send_message(chat_id, p1, parse_mode="Markdown")

# ----------------- مدیریت دکمه‌های شیشه‌ای (Callback Query) -----------------
@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    chat_id = call.message.chat.id
    data = call.data
    
    if data == "cancel_state":
        action_state[chat_id] = None
        direct_msg_basket.pop(chat_id, None)
        try: bot.edit_message_text("❌ عملیات لغو و سبد خالی شد. ربات آماده کار است.", chat_id=chat_id, message_id=call.message.message_id, reply_markup=main_inline_menu(is_admin=(chat_id in ADMIN_CHAT_IDS)))
        except: bot.send_message(chat_id, "❌ عملیات لغو شد.", reply_markup=main_inline_menu(is_admin=(chat_id in ADMIN_CHAT_IDS)))
        return
        
    if data == "close_panel":
        try: bot.delete_message(chat_id, call.message.message_id)
        except: pass
        return

    if data == "cancel_send":
        cancel_operation[chat_id] = True
        try: bot.answer_callback_query(call.id, "در حال لغو عملیات...", show_alert=False)
        except: pass
        return
        
    try: bot.answer_callback_query(call.id)
    except: pass

    if data.startswith("stats_"):
        try:
            parts = data.split("_")
            target_chat, target_thread = parts[1], parts[2]
            polls = load_polls()
            topic_polls = []
            
            clean_target = str(target_chat).replace("-100", "").replace("@", "").strip().lower()
            clean_thread = str(target_thread).strip()

            for pid, pdata in polls.items():
                db_chat = str(pdata.get('chat_id', '')).replace("-100", "").replace("@", "").strip().lower()
                db_thread = str(pdata.get('thread_id', 'None')).strip()
                if db_chat == clean_target:
                    if clean_thread == "None" or db_thread == "None" or db_thread == clean_thread:
                        topic_polls.append(pdata)
            
            if not topic_polls:
                bot.answer_callback_query(call.id, "⚠️ هیچ کوییزی برای آمارگیری پیدا نشد!", show_alert=True)
                return
                
            total_quizzes = len(topic_polls)
            max_participants = max((p.get('total_voter_count', 0) for p in topic_polls), default=0)
            total_votes = sum(p.get('total_voter_count', 0) for p in topic_polls)
            avg_participants = total_votes / total_quizzes if total_quizzes > 0 else 0

            hardest_quiz, easiest_quiz = None, None
            min_ratio, max_ratio = 2.0, -1.0

            for p in topic_polls:
                tv = p.get('total_voter_count', 0)
                cv = p.get('correct_voter_count', 0)
                if tv > 0:
                    ratio = cv / tv
                    if ratio < min_ratio: min_ratio, hardest_quiz = ratio, p
                    if ratio > max_ratio: max_ratio, easiest_quiz = ratio, p

            report = f"📝 **تعداد کل سوالات:** `{total_quizzes}` عدد\n"
            report += f"👥 **بیشترین مشارکت:** `{max_participants}` نفر\n"
            report += f"📈 **میانگین مشارکت:** `{avg_participants:.1f}` نفر\n"

            if hardest_quiz and min_ratio <= 1.0:
                report += f"\n🔥 **سخت‌ترین سوال:** ({min_ratio*100:.1f}% پاسخ صحیح)\n❓ {hardest_quiz['question'][:60]}...\n"
            if easiest_quiz and max_ratio >= 0:
                report += f"\n🟢 **آسان‌ترین سوال:** ({max_ratio*100:.1f}% پاسخ صحیح)\n❓ {easiest_quiz['question'][:60]}..."

            current_text = call.message.caption if call.message.caption else call.message.text
            if not current_text: current_text = ""
                
            delimiter = "\n\n➖➖➖➖➖➖➖➖\n📊 **آمار زنده کوییزها:**\n"
            base_text = current_text.split("\n\n➖➖➖➖➖➖➖➖\n")[0]
            new_text = base_text + delimiter + report
            
            if new_text.strip() == current_text.strip():
                bot.answer_callback_query(call.id, "✅ آمار در حال حاضر آپدیت است.")
                return
                
            if call.message.animation or call.message.photo or call.message.video or call.message.document:
                bot.edit_message_caption(caption=new_text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="Markdown", reply_markup=call.message.reply_markup)
            else:
                bot.edit_message_text(text=new_text, chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="Markdown", reply_markup=call.message.reply_markup)
        except Exception as e:
            bot.answer_callback_query(call.id, f"⚠️ خطا در بروزرسانی: {e}", show_alert=True)
        return

    if data == "send_direct_basket":
        dest = direct_msg_target.get(chat_id)
        if not dest:
            bot.send_message(chat_id, "⚠️ تاپیک مقصد یافت نشد!")
            return
        bot.edit_message_text("🚀 در حال پردازش و ارسال گروهی (آلبوم) به تاپیک...", chat_id=chat_id, message_id=call.message.message_id, parse_mode="Markdown")
        try:
            if flush_direct_basket(chat_id, dest):
                bot.send_message(chat_id, "✅ **عملیات با موفقیت انجام شد!**", reply_markup=main_inline_menu(is_admin=(chat_id in ADMIN_CHAT_IDS)), parse_mode="Markdown")
            else:
                bot.send_message(chat_id, "⚠️ سبد شما خالی است!")
        except Exception as e:
            bot.send_message(chat_id, f"❌ خطا در ارسال گروهی: {e}")
            
        action_state[chat_id] = None
        direct_msg_basket.pop(chat_id, None)
        direct_msg_target.pop(chat_id, None)
        return

    if data == "btn_make_pv":
        bot_mode[chat_id] = "PV"
        action_state[chat_id] = None
        bot.send_message(chat_id, "📝 **حالت شخصی فعال شد.** متن یا فایل `.txt` را بفرستید:")

    elif data == "btn_set_topic":
        if chat_id not in ADMIN_CHAT_IDS: return
        topics = load_topics()
        markup = InlineKeyboardMarkup(row_width=2)
        for t_name in topics: markup.add(InlineKeyboardButton(f"📌 {t_name}", callback_data=f"topic_{t_name}"))
        markup.add(InlineKeyboardButton("➕ افزودن تاپیک جدید با لینک", callback_data="add_new_topic_link"))
        if topics: markup.add(InlineKeyboardButton("🗑 حذف تاپیک", callback_data="manage_delete_topics"))
        markup.add(InlineKeyboardButton("🔙 انصراف", callback_data="cancel_state"))
        bot.edit_message_text("🎯 **مقصد ارسال کوییزها کجاست؟**", chat_id=chat_id, message_id=call.message.message_id, reply_markup=markup, parse_mode="Markdown")

    elif data == "btn_get_prompts":
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            InlineKeyboardButton("🏥 پرامپت بالینی", callback_data="get_prompt_clinical"),
            InlineKeyboardButton("📖 پرامپت یادگیری", callback_data="get_prompt_learning")
        )
        markup.add(InlineKeyboardButton("🔙 انصراف", callback_data="cancel_state"))
        bot.edit_message_text("🎯 **کدام پرامپت را می‌خواهید دریافت کنید؟**", chat_id=chat_id, message_id=call.message.message_id, reply_markup=markup, parse_mode="Markdown")

    elif data == "set_setting_open":
        action_state[chat_id] = "SET_SETTING_OPEN"
        bot.send_message(chat_id, "✍️ **متن پیام آغازین پیش‌فرض را بفرستید (از `{name}` برای نام درس استفاده کنید):**", reply_markup=cancel_markup(), parse_mode="Markdown")
    
    elif data == "set_setting_close":
        action_state[chat_id] = "SET_SETTING_CLOSE"
        bot.send_message(chat_id, "✍️ **متن پیام پایانی پیش‌فرض را بفرستید:**", reply_markup=cancel_markup(), parse_mode="Markdown")
        
    elif data == "set_setting_gif":
        action_state[chat_id] = "SET_SETTING_GIF"
        bot.send_message(chat_id, "📥 **لطفاً گیف (انیمیشن) مورد نظر خود را بفرستید:**", reply_markup=cancel_markup(), parse_mode="Markdown")

    elif data in ["add_open_msg", "add_open_msg_keep_topic"]:
        action_state[chat_id] = "WAITING_FOR_OPENING_MSG_TEXT"
        bot.send_message(chat_id, "✍️ **لطفاً فقط «نام استاد» یا «نام بخش» را بفرستید:**", reply_markup=cancel_markup(), parse_mode="Markdown")

    elif data == "send_default_closing":
        dest = last_quiz_dest.get(chat_id)
        if dest:
            settings = load_settings()
            gif_file = settings.get("close_gif", "https://media.giphy.com/media/m3ZpIjWDMBxT6B3r1O/giphy.gif")
            caption_text = settings.get("close_text", "🏁 **پایان کوییزهای این درس!**")
            
            stats_markup = InlineKeyboardMarkup()
            stats_markup.add(InlineKeyboardButton("📊 بروزرسانی و مشاهده آمار", callback_data=f"stats_{dest['target']}_{dest['thread']}"))

            try:
                msg_kwargs = {'chat_id': dest['target'], 'animation': gif_file, 'caption': caption_text, 'parse_mode': 'Markdown', 'reply_markup': stats_markup}
                if dest['thread']: msg_kwargs['message_thread_id'] = dest['thread']
                try: sent_msg = bot.send_animation(**msg_kwargs)
                except Exception:
                    fallback_kwargs = {'chat_id': dest['target'], 'text': caption_text, 'parse_mode': 'Markdown', 'reply_markup': stats_markup}
                    if dest['thread']: fallback_kwargs['message_thread_id'] = dest['thread']
                    sent_msg = bot.send_message(**fallback_kwargs)
                    
                link = generate_message_link(dest['target'], sent_msg.message_id, dest['thread'])
                bot.edit_message_text(f"🚀 **پیام پایانی با موفقیت ارسال شد!**\n🔗 [لینک مستقیم پیام پایانی]({link})", chat_id=chat_id, message_id=call.message.message_id, parse_mode="Markdown", disable_web_page_preview=True)
                send_auto_hyperlinks_index(dest['target'], dest['thread'])
            except Exception as e: bot.edit_message_text(f"❌ خطا در ارسال پیام پایانی: {e}", chat_id=chat_id, message_id=call.message.message_id)
            last_quiz_dest.pop(chat_id, None)

    elif data == "send_custom_closing":
        action_state[chat_id] = "WAITING_FOR_MANUAL_CLOSING"
        bot.send_message(chat_id, "✍️ **متن، عکس، گیف یا فایل پیام پایانی خود را بفرستید:**", reply_markup=cancel_markup(), parse_mode="Markdown")

    elif data == "skip_closing_now":
        bot.edit_message_text("✅ **آماده دریافت فایل/جزوه بعدی بدون تغییر مقصد...**", chat_id=chat_id, message_id=call.message.message_id, parse_mode="Markdown")

    elif data in ["manage_delete_topics", "manage_delete_topics_direct"]:
        topics = load_topics()
        markup = InlineKeyboardMarkup(row_width=2)
        origin = "normal" if data == "manage_delete_topics" else "direct"
        for t_name in topics: markup.add(InlineKeyboardButton(f"❌ حذف {t_name}", callback_data=f"del_topic_{t_name}_{origin}"))
        bot.send_message(chat_id, "🗑 **کدام تاپیک را می‌خواهید حذف کنید؟**", reply_markup=markup, parse_mode="Markdown")

    elif data.startswith("del_topic_"):
        payload = data.split("del_topic_", 1)[1]
        topic_name, origin = payload.rsplit('_', 1)
        topics = load_topics()
        if topic_name in topics:
            del topics[topic_name]
            save_topics(topics)
            markup = InlineKeyboardMarkup(row_width=2)
            for t_name in topics: markup.add(InlineKeyboardButton(f"❌ حذف {t_name}", callback_data=f"del_topic_{t_name}_{origin}"))
            bot.edit_message_text("🗑 **کدام تاپیک را می‌‌خواهید حذف کنید؟**", chat_id=chat_id, message_id=call.message.message_id, reply_markup=markup, parse_mode="Markdown")

    elif data == "get_prompt_clinical":
        bot.send_message(chat_id, f"🏥 **پرامپت کوییز بالینی:**\n```\n{CLINICAL_PROMPT}\n```", parse_mode="Markdown")

    elif data == "get_prompt_learning":
        bot.send_message(chat_id, f"📖 **پرامپت کوییز یادگیری:**\n```\n{LEARNING_PROMPT}\n```", parse_mode="Markdown")

    elif data.startswith("set_ai_prompt_"):
        prompt_type = data.split("set_ai_prompt_")[1]
        selected_ai_prompt_type[chat_id] = prompt_type
        action_state[chat_id] = "WAITING_FOR_TEXT_AI"
        label = "🏥 بالینی (کیس‌محور)" if prompt_type == "clinical" else "📖 یادگیری (مروری)"
        bot.send_message(chat_id, f"✅ **حالت انتخاب‌شده:** `{label}`\n\n🧠 **لطفاً متن جزوه را ارسال کنید:**", reply_markup=cancel_markup(), parse_mode="Markdown")

    elif data.startswith("topic_"):
        topic_name = data.split("topic_")[1]
        topics = load_topics()
        if topic_name in topics:
            bot_target[chat_id] = {'chat': topics[topic_name]['chat'], 'thread': topics[topic_name]['thread']}
            bot_mode[chat_id] = "CHANNEL"
            bot.send_message(chat_id, f"✅ **مقصد تنظیم شد:** `[ {topic_name} ]`", parse_mode="Markdown")
            prompt_opening_msg(chat_id)
            
    elif data.startswith("direct_topic_"):
        topic_name = data.split("direct_topic_")[1]
        topics = load_topics()
        if topic_name in topics:
            direct_msg_target[chat_id] = {'chat': topics[topic_name]['chat'], 'thread': topics[topic_name]['thread']}
            action_state[chat_id] = "WAITING_FOR_DIRECT_MESSAGE"
            direct_msg_basket[chat_id] = []
            bot.send_message(chat_id, f"🎯 تاپیک **[ {topic_name} ]** انتخاب شد.\n\n✍️ **فایل یا پیام خود را بفرستید:**", reply_markup=basket_markup(), parse_mode="Markdown")

    elif data == "add_new_topic_link":
        action_state[chat_id] = "WAITING_FOR_NEW_LINK"
        bot.send_message(chat_id, "🎯 **لطفاً لینک پیامِ داخل تاپیک مورد نظر را بفرستید:**", reply_markup=cancel_markup(), parse_mode="Markdown")
        
    elif data == "add_new_direct_link":
        action_state[chat_id] = "WAITING_FOR_NEW_DIRECT_LINK"
        bot.send_message(chat_id, "🎯 **لطفاً لینک پیامِ تاپیک مورد نظر برای ارسال پیام مستقیم را بفرستید:**", reply_markup=cancel_markup(), parse_mode="Markdown")

    elif data == "skip_open_msg":
        opening_message.pop(chat_id, None)
        bot.send_message(chat_id, "✅ **آماده دریافت جزوه!**\nمتن یا فایل (`.txt`) خود را بفرستید.", parse_mode="Markdown")

# ----------------- گیرنده سبد پیام‌ها (Media Basket) -----------------
@bot.message_handler(func=lambda message: action_state.get(message.chat.id) in ["WAITING_FOR_DIRECT_MESSAGE", "WAITING_FOR_MANUAL_CLOSING"], content_types=['text', 'photo', 'video', 'document', 'audio', 'voice', 'animation', 'sticker', 'video_note'])
def handle_universal_send(message):
    chat_id = message.chat.id
    state = action_state.get(chat_id)
    
    if message.content_type == 'text' and message.text == "🔙 انصراف":
        action_state[chat_id] = None
        direct_msg_basket.pop(chat_id, None)
        markup = admin_keyboard(is_owner=(chat_id == OWNER_ID)) if chat_id in ADMIN_CHAT_IDS else member_keyboard()
        bot.send_message(chat_id, "❌ عملیات لغو شد.", reply_markup=markup)
        return

    if state == "WAITING_FOR_DIRECT_MESSAGE":
        if message.content_type == 'text' and message.text == "📤 ارسال همه به تاپیک (آلبوم)":
            dest = direct_msg_target.get(chat_id)
            if not dest:
                bot.send_message(chat_id, "⚠️ تاپیک مقصد یافت نشد!")
                return
            bot.send_message(chat_id, "🚀 در حال پردازش و ارسال گروهی (آلبوم) به تاپیک...", parse_mode="Markdown")
            try:
                if flush_direct_basket(chat_id, dest):
                    bot.send_message(chat_id, "✅ **عملیات با موفقیت انجام شد!**", reply_markup=admin_keyboard(is_owner=(chat_id == OWNER_ID)) if chat_id in ADMIN_CHAT_IDS else member_keyboard(), parse_mode="Markdown")
                else:
                    bot.send_message(chat_id, "⚠️ سبد شما خالی است!")
            except Exception as e:
                bot.send_message(chat_id, f"❌ خطا در ارسال گروهی: {e}")
                
            action_state[chat_id] = None
            direct_msg_basket.pop(chat_id, None)
            direct_msg_target.pop(chat_id, None)
            return

        item_data = {'message_id': message.message_id, 'caption': message.caption}
        if message.photo: item_data['type'], item_data['file_id'] = 'photo', message.photo[-1].file_id
        elif message.video: item_data['type'], item_data['file_id'] = 'video', message.video.file_id
        elif message.document: item_data['type'], item_data['file_id'] = 'document', message.document.file_id
        elif message.audio: item_data['type'], item_data['file_id'] = 'audio', message.audio.file_id
        else: item_data['type'] = 'other'

        basket = direct_msg_basket.get(chat_id, [])
        basket.append(item_data)
        direct_msg_basket[chat_id] = basket
        bot.send_message(chat_id, f"📥 **دریافت شد!** تا الان **{len(basket)}** فایل/پیام در سبد قرار گرفت.", reply_markup=basket_markup())
                
    elif state == "WAITING_FOR_MANUAL_CLOSING":
        dest = last_quiz_dest.get(chat_id)
        if dest:
            stats_markup = InlineKeyboardMarkup()
            stats_markup.add(InlineKeyboardButton("📊 بروزرسانی و مشاهده آمار", callback_data=f"stats_{dest['target']}_{dest['thread']}"))
            try:
                copied_msg = bot.copy_message(chat_id=dest['target'], from_chat_id=chat_id, message_id=message.message_id, message_thread_id=dest['thread'], reply_markup=stats_markup)
                link = generate_message_link(dest['target'], copied_msg.message_id, dest['thread'])
                bot.send_message(chat_id, f"🚀 **پیام پایانی با موفقیت ارسال شد!**\n\n🔗 [لینک مستقیم]({link})", parse_mode="Markdown", disable_web_page_preview=True, reply_markup=admin_keyboard(is_owner=(chat_id == OWNER_ID)) if chat_id in ADMIN_CHAT_IDS else member_keyboard())
                send_auto_hyperlinks_index(dest['target'], dest['thread'])
            except Exception as e:
                bot.send_message(chat_id, f"❌ خطا در ارسال پیام پایانی: {e}", reply_markup=admin_keyboard(is_owner=(chat_id == OWNER_ID)) if chat_id in ADMIN_CHAT_IDS else member_keyboard())
            action_state[chat_id] = None
            last_quiz_dest.pop(chat_id, None)

# ----------------- هندلر فایل‌ها -----------------
@bot.message_handler(content_types=['document', 'animation', 'video', 'photo'])
def handle_media_messages(message):
    chat_id = message.chat.id
    if action_state.get(chat_id) == "SET_SETTING_GIF":
        file_id = None
        if message.animation: file_id = message.animation.file_id
        elif message.video: file_id = message.video.file_id
        elif message.document and message.document.mime_type in ['video/mp4', 'image/gif']: file_id = message.document.file_id
        elif message.photo: file_id = message.photo[-1].file_id

        if file_id:
            settings = load_settings()
            settings["close_gif"] = file_id
            save_settings(settings)
            action_state[chat_id] = None
            bot.reply_to(message, "✅ **گیف پیش‌فرض ذخیره شد.**", parse_mode="Markdown", reply_markup=admin_keyboard(is_owner=(chat_id == OWNER_ID)))
        else:
            bot.reply_to(message, "❌ لطفاً فقط فایل متحرک (گیف یا ویدیو) بفرستید.")
        return

    if message.document and message.document.file_name:
        if message.document.file_name.lower().endswith('.txt'):
            try:
                waiting_msg = bot.reply_to(message, "📄 **در حال استخراج...**")
                log_message_id(chat_id, waiting_msg.message_id)
                file_info = bot.get_file(message.document.file_id)
                downloaded_file = bot.download_file(file_info.file_path)
                text_content = downloaded_file.decode('utf-8', errors='ignore')
                
                target, thread = chat_id, None
                if bot_mode.get(chat_id) == "CHANNEL":
                    t_data = bot_target.get(chat_id, {})
                    target = t_data.get("chat", chat_id)
                    thread = t_data.get("thread", None)
                    
                parse_and_create_polls(chat_id, text_content, message, target_chat_id=target, thread_id=thread)
            except Exception as e: bot.reply_to(message, f"❌ خطا: {e}")
        else:
            bot.reply_to(message, "⚠️ فقط فرمت `.txt` پشتیبانی می‌شود.")

# ----------------- دستورات Start و Menu -----------------
@bot.message_handler(commands=['start', 'cancel', 'menu'])
def send_welcome(message):
    save_user_silent(message.from_user)
    chat_id = message.chat.id
    bot_mode[chat_id] = "PV"
    action_state[chat_id] = None
    
    markup_reply = member_keyboard(is_admin=(chat_id in ADMIN_CHAT_IDS))
    markup_inline = main_inline_menu(is_admin=(chat_id in ADMIN_CHAT_IDS))
    
    msg = bot.send_message(chat_id, "✨ **منوی دسترسی سریع ربات** 👋\n\nیکی از گزینه‌های زیر را انتخاب کنید:", reply_markup=markup_reply, parse_mode="Markdown")
    bot.send_message(chat_id, "🎛 **دسترسی شیشه‌ای:**", reply_markup=markup_inline, parse_mode="Markdown")
    log_message_id(chat_id, msg.message_id)

@bot.message_handler(commands=['retry'])
def handle_retry(message):
    chat_id = message.chat.id
    data = failed_quizzes_memory.get(chat_id)
    if data:
        bot.send_message(chat_id, "🔄 **در حال تلاش مجدد...**")
        parse_and_create_polls(chat_id, data['text'], message, target_chat_id=data['target'], thread_id=data['thread'])
    else: bot.send_message(chat_id, "📭 سوال ناموفقی وجود ندارد.")

# ----------------- پردازش پیام‌های متنی -----------------
@bot.message_handler(func=lambda message: True)
def handle_all_messages(message):
    chat_id = message.chat.id
    text_raw = message.text
    if not text_raw: return

    if text_raw == "🔙 انصراف":
        action_state[chat_id] = None
        direct_msg_basket.pop(chat_id, None)
        markup = admin_keyboard(is_owner=(chat_id == OWNER_ID)) if chat_id in ADMIN_CHAT_IDS else member_keyboard()
        bot.send_message(chat_id, "❌ عملیات لغو شد.", reply_markup=markup)
        return

    if text_raw == "📚 راهنمای جامع ادمین‌ها" and (chat_id in ADMIN_CHAT_IDS):
        send_admin_manual(chat_id)
        return
        
    if text_raw.strip() == "ثبت":
        if message.reply_to_message and message.reply_to_message.poll:
            poll = message.reply_to_message.poll
            poll_id = str(poll.id)
            polls = load_polls()
            if poll_id not in polls:
                correct_idx = poll.correct_option_id
                correct_votes = poll.options[correct_idx].voter_count if (correct_idx is not None and len(poll.options) > correct_idx) else 0
                polls[poll_id] = {
                    'chat_id': str(message.chat.id),
                    'thread_id': str(message.message_thread_id) if message.message_thread_id else "None",
                    'question': poll.question,
                    'correct_option_id': correct_idx,
                    'total_voter_count': poll.total_voter_count,
                    'correct_voter_count': correct_votes,
                    'timestamp': time.time()
                }
                save_polls(polls)
                bot.reply_to(message, "✅ **کوییز با موفقیت به دیتابیس آمار اضافه شد!**", parse_mode="Markdown")
            else:
                bot.reply_to(message, "این کوییز از قبل ثبت شده است. 👍")
            return
        else:
            bot.reply_to(message, "⚠ لطفاً کلمه «ثبت» را روی یک کوییز ریپلای کنید.")
            return

    if text_raw.strip() in ["هایپرلینک", "لینکها", "لینک‌ها"]:
        indexes = load_indexes()
        clean_chat = str(message.chat.id).replace('-100', '').replace('@', '').strip().lower()
        clean_thread = str(message.message_thread_id) if message.message_thread_id else "None"
        items = indexes.get(f"{clean_chat}_{clean_thread}", [])
        if not items:
            bot.reply_to(message, "⚠ هنوز هیچ پیام آغازینی ثبت نشده است.")
            return
        lines = [f"▫️ [{itm['title'].replace('[','').replace(']','')}]({itm['link']})" for itm in items]
        bot.send_message(message.chat.id, "📌 **دسترسی سریع به کوئیزهای این تاپیک:**\n\n" + "\n\n".join(lines), message_thread_id=message.message_thread_id, parse_mode="Markdown", disable_web_page_preview=True)
        return

    if action_state.get(chat_id) == "SET_SETTING_OPEN":
        settings = load_settings()
        settings["open_template"] = text_raw
        save_settings(settings)
        action_state[chat_id] = None
        bot.send_message(chat_id, "✅ **پیام آغازین ذخیره شد.**", parse_mode="Markdown", reply_markup=admin_keyboard(is_owner=(chat_id == OWNER_ID)))
        return

    if action_state.get(chat_id) == "SET_SETTING_CLOSE":
        settings = load_settings()
        settings["close_text"] = text_raw
        save_settings(settings)
        action_state[chat_id] = None
        bot.send_message(chat_id, "✅ **پیام پایانی ذخیره شد.**", parse_mode="Markdown", reply_markup=admin_keyboard(is_owner=(chat_id == OWNER_ID)))
        return

    if action_state.get(chat_id) == "WAITING_FOR_NEW_DIRECT_LINK":
        parsed_chat, parsed_thread = parse_telegram_link(text_raw)
        if parsed_chat:
            direct_msg_target[chat_id] = {'chat': parsed_chat, 'thread': parsed_thread}
            action_state[chat_id] = "WAITING_FOR_DIRECT_MESSAGE"
            direct_msg_basket[chat_id] = []
            msg = bot.send_message(chat_id, "✅ **لینک شناسایی شد.**\n\n✍️ حالا فایل‌ها یا پیام خود را بفرستید:", reply_markup=basket_markup(), parse_mode="Markdown")
            direct_msg_status[chat_id] = msg.message_id
        else: bot.send_message(chat_id, "❌ لینک اشتباه است.")
        return

    if action_state.get(chat_id) == "WAITING_FOR_OPENING_MSG_TEXT":
        settings = load_settings()
        template = settings.get("open_template", "📚 **کوییزهای {name}** 🎯")
        final_opening_msg = template.replace("{name}", text_raw)
        opening_message[chat_id] = final_opening_msg
        action_state[chat_id] = None
        bot.send_message(chat_id, f"✅ **پیام آغازین آماده شد:**\n\n{final_opening_msg}\n\n📥 **حالا فایل یا متن سوالات را بفرستید:**", reply_markup=cancel_markup(), parse_mode="Markdown")
        return

    if action_state.get(chat_id) == "WAITING_FOR_NEW_LINK":
        parsed_chat, parsed_thread = parse_telegram_link(text_raw)
        if parsed_chat:
            temp_target_data[chat_id] = {'chat': parsed_chat, 'thread': parsed_thread}
            action_state[chat_id] = "WAITING_FOR_TOPIC_NAME"
            bot.send_message(chat_id, "✅ **لینک شناسایی شد.** نام تاپیک را وارد کنید:", reply_markup=cancel_markup(), parse_mode="Markdown")
        else: bot.send_message(chat_id, "❌ لینک اشتباه است.")
        return

    if action_state.get(chat_id) == "WAITING_FOR_TOPIC_NAME":
        topic_name = text_raw.strip()
        topics = load_topics()
        t_data = temp_target_data.get(chat_id)
        if t_data:
            topics[topic_name] = t_data
            save_topics(topics)
            bot_target[chat_id] = t_data
            bot_mode[chat_id] = "CHANNEL"
            action_state[chat_id] = None
            bot.send_message(chat_id, f"🎉 **تاپیک «{topic_name}» ذخیره شد.**")
            prompt_opening_msg(chat_id)
        return

    if text_raw == "🛠 ساخت کوییز (تست در پی‌وی)":
        bot_mode[chat_id] = "PV"
        action_state[chat_id] = None
        bot.send_message(chat_id, "📝 **حالت شخصی فعال شد.** متن/فایل را بفرستید:", reply_markup=cancel_markup())
        
    elif text_raw == "📣 تنظیم مقصد (انتخاب از تاپیک‌ها)":
        if chat_id not in ADMIN_CHAT_IDS: return
        topics = load_topics()
        markup = InlineKeyboardMarkup(row_width=2)
        for t_name in topics: markup.add(InlineKeyboardButton(f"📌 {t_name}", callback_data=f"topic_{t_name}"))
        markup.add(InlineKeyboardButton("➕ افزودن تاپیک جدید با لینک", callback_data="add_new_topic_link"))
        if topics: markup.add(InlineKeyboardButton("🗑 حذف تاپیک", callback_data="manage_delete_topics"))
        markup.add(InlineKeyboardButton("🔙 انصراف", callback_data="cancel_state"))
        bot.send_message(chat_id, "🎯 **مقصد ارسال کوییزها کجاست؟**", reply_markup=markup, parse_mode="Markdown")
        
    elif text_raw == "📢 کانال کوییز مامز": bot.send_message(chat_id, f"📥 لینک ورود:\n{QUIZ_MOMS_LINK}")
    elif text_raw == "💡 راهنمای ساخت": bot.send_message(chat_id, "📖 **راهنمای ساخت:**\n`#Q پایتخت ایران کجاست؟\nشیراز\nتهران\nاصفهان\nتبریز\n2\n#HINT نکته: تهران پایتخت است.`", parse_mode="Markdown")
    
    elif text_raw == "🤖 دریافت پرامپت‌های هوش مصنوعی":
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(InlineKeyboardButton("🏥 پرامپت بالینی", callback_data="get_prompt_clinical"), InlineKeyboardButton("📖 پرامپت یادگیری", callback_data="get_prompt_learning"))
        markup.add(InlineKeyboardButton("🔙 انصراف", callback_data="cancel_state"))
        bot.send_message(chat_id, "🎯 **کدام پرامپت را می‌خواهید؟**", reply_markup=markup, parse_mode="Markdown")

    elif text_raw == "🔄 ری‌استارت ربات":
        bot_mode[chat_id] = "PV"
        opening_message.pop(chat_id, None)
        last_quiz_dest.pop(chat_id, None)
        action_state[chat_id] = None
        cancel_operation[chat_id] = False
        bot.send_message(chat_id, "🔄 **ری‌استارت شد.**", reply_markup=member_keyboard(is_admin=(chat_id in ADMIN_CHAT_IDS)))
        
    elif text_raw == "👨‍💻 پنل ادمین":
        if chat_id in ADMIN_CHAT_IDS: 
            bot.send_message(chat_id, "🎛 **پنل مدیریت پیشرفته ربات:**", reply_markup=admin_keyboard(is_owner=(chat_id == OWNER_ID)), parse_mode="Markdown")

    elif text_raw == "🔙 بازگشت به منوی اصلی":
        bot.send_message(chat_id, "🔙 **منوی اصلی:**", reply_markup=member_keyboard(is_admin=(chat_id in ADMIN_CHAT_IDS)))

    elif text_raw == "🤖 تبدیل متن به کوییز (AI)":
        if chat_id not in ADMIN_CHAT_IDS: return
        if not client: return bot.send_message(chat_id, "❌ کلید GROQ_API_KEY تنظیم نشده است.")
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(InlineKeyboardButton("🏥 بالینی", callback_data="set_ai_prompt_clinical"), InlineKeyboardButton("📖 یادگیری", callback_data="set_ai_prompt_learning"))
        bot.send_message(chat_id, "🎯 **چه نوع کوییزی ساخته شود؟**", reply_markup=markup, parse_mode="Markdown")

    elif text_raw == "✨ اصلاح فرمت متن خام (AI)":
        if chat_id not in ADMIN_CHAT_IDS: return
        if not client: return bot.send_message(chat_id, "❌ کلید GROQ_API_KEY تنظیم نشده است.")
        selected_ai_prompt_type[chat_id] = "format"
        action_state[chat_id] = "WAITING_FOR_TEXT_AI"
        bot.send_message(chat_id, "✨ **متن نامرتب را بفرستید:**", reply_markup=cancel_markup(), parse_mode="Markdown")

    elif text_raw == "💬 ارسال پیام مستقیم به تاپیک":
        if chat_id not in ADMIN_CHAT_IDS: return
        topics = load_topics()
        markup = InlineKeyboardMarkup(row_width=2)
        for t_name in topics: markup.add(InlineKeyboardButton(f"📌 {t_name}", callback_data=f"direct_topic_{t_name}"))
        markup.add(InlineKeyboardButton("➕ افزودن تاپیک با لینک", callback_data="add_new_direct_link"))
        if topics: markup.add(InlineKeyboardButton("🗑 حذف", callback_data="manage_delete_topics_direct"))
        bot.send_message(chat_id, "💬 **کدام تاپیک را انتخاب می‌کنید؟**", reply_markup=markup, parse_mode="Markdown")

    elif text_raw == "📦 دریافت پکیج متنی کوییزها":
        if chat_id not in ADMIN_CHAT_IDS: return
        q_list = user_quizzes_text.get(chat_id, [])
        if q_list:
            full_text = "\n\n".join(q_list)
            if len(full_text) > 4000:
                bio = io.BytesIO(full_text.encode('utf-8'))
                bio.name = f"package_{chat_id}.txt"
                bot.send_document(chat_id, bio)
            else: bot.send_message(chat_id, f"📦 پکیج:\n\n{full_text}")
        else: bot.send_message(chat_id, "📭 خالی است.")

    elif text_raw == "⚙️ تنظیمات پیام‌ها و گیف":
        if chat_id not in ADMIN_CHAT_IDS: return
        markup = InlineKeyboardMarkup(row_width=1)
        markup.add(
            InlineKeyboardButton("ویرایش پیام آغازین", callback_data="set_setting_open"),
            InlineKeyboardButton("ویرایش پیام پایانی", callback_data="set_setting_close"),
            InlineKeyboardButton("ویرایش گیف پایانی (آپلود)", callback_data="set_setting_gif")
        )
        bot.send_message(chat_id, "⚙️ **چه چیزی ویرایش شود؟**", reply_markup=markup, parse_mode="Markdown")

    elif text_raw == "👥 آمار و لیست کاربران":
        if chat_id != OWNER_ID: return
        users_list = get_all_users()
        if not users_list: bot.send_message(chat_id, "📊 لیست خالی است.")
        else: bot.send_message(chat_id, f"📊 آمار: {len(users_list)} نفر\n\n" + "\n".join(users_list), parse_mode=None)

    elif text_raw == "🧹 پاکسازی و خلوت کردن چت":
        if chat_id not in ADMIN_CHAT_IDS: return
        bot.send_message(chat_id, "🧹 **در حال پاکسازی...**", parse_mode="Markdown")
        current_id = message.message_id
        msg_ids = list(range(max(1, current_id - 99), current_id + 1))
        try: bot.delete_messages(chat_id, msg_ids)
        except: 
            for mid in reversed(msg_ids):
                try: bot.delete_message(chat_id, mid)
                except: pass
        bot.send_message(chat_id, "✨ **چت خلوت شد.**", reply_markup=admin_keyboard(is_owner=(chat_id == OWNER_ID)))

    elif text_raw == "🔄 ری‌استارت کامل حافظه":
        if chat_id not in ADMIN_CHAT_IDS: return
        user_quizzes_text[chat_id] = []
        bot.send_message(chat_id, "🔄 **حافظه موقت پاک شد.**")

    else:
        target, thread = chat_id, None
        if bot_mode.get(chat_id) == "CHANNEL":
            t_data = bot_target.get(chat_id, {})
            target = t_data.get("chat", chat_id)
            thread = t_data.get("thread", None)
            
        if (chat_id in ADMIN_CHAT_IDS) and action_state.get(chat_id) == "WAITING_FOR_TEXT_AI" and client:
            action_state[chat_id] = None
            prompt_type = selected_ai_prompt_type.get(chat_id, "clinical")
            system_prompt = CLINICAL_PROMPT if prompt_type == "clinical" else (LEARNING_PROMPT if prompt_type == "learning" else FORMATTER_PROMPT)
            
            bot.reply_to(message, "⚡ در حال پردازش متن با هوش مصنوعی...")
            try:
                res = client.chat.completions.create(
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": f"این متن را بررسی کن:\n\n{text_raw}"}
                    ],
                    model="llama-3.3-70b-versatile", # مدل جدید و فعال Groq
                    temperature=0.3,
                )
                generated_text = res.choices[0].message.content.strip()
                cleaned_text = fix_persian_spelling(generated_text)
                append_quiz_text(chat_id, cleaned_text)
                
                if prompt_type == "format": bot.send_message(chat_id, f"✅ متن اصلاح شده:\n\n{cleaned_text}")
                parse_and_create_polls(chat_id, cleaned_text, message, target_chat_id=target, thread_id=thread)
            except Exception as e: bot.send_message(chat_id, f"❌ خطای AI: {e}")
        else:
            if chat_id in ADMIN_CHAT_IDS:
                append_quiz_text(chat_id, text_raw)
            parse_and_create_polls(chat_id, text_raw, message, target_chat_id=target, thread_id=thread)

# ----------------- مسیرهای Webhook برای اجرا در Serverless -----------------
@app.route('/', methods=['GET'])
def index():
    return "✅ ربات کوییز در حالت سرورلس فعال است!", 200

@app.route(f'/{TOKEN}', methods=['POST'])
def webhook():
    if request.headers.get('content-type') == 'application/json':
        json_string = request.get_data().decode('utf-8')
        update = telebot.types.Update.de_json(json_string)
        bot.process_new_updates([update])
        return "OK", 200
    return "Forbidden", 403

@app.route('/set_webhook', methods=['GET'])
def set_webhook():
    host_url = request.host_url.rstrip('/').replace("http://", "https://")
    webhook_url = f"{host_url}/{TOKEN}"
    bot.remove_webhook()
    bot.set_webhook(url=webhook_url)
    return f"✅ Webhook successfully set to: {webhook_url}", 200

# ----------------- تشخیص هوشمند محیط اجرا (لوکال یا سرور) -----------------
if __name__ == "__main__":
    # اگر متغیر PORT یا WEBHOOK_MODE وجود نداشت، یعنی روی سیستم شخصی (لوکال) هستیم
    if not os.environ.get("VERCEL") and not os.environ.get("WEBHOOK_MODE"):
        print("🔄 در حال حذف وبهوک‌های قبلی و شروع حالت Polling (مخصوص تست لوکال)...")
        try:
            bot.remove_webhook()
            print("✅ ربات فعال شد! در حال گوش دادن به پیام‌ها...")
            bot.infinity_polling(timeout=30, long_polling_timeout=30, skip_pending=True)
        except Exception as e:
            print(f"❌ خطا در اتصال به تلگرام (فیلترشکن یا پروکسی خود را بررسی کنید): {e}")
    else:
        app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))