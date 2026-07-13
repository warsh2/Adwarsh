import telebot
from telebot import types
import os
import threading
from flask import Flask
from pymongo import MongoClient
from datetime import datetime, timezone
from hijri_converter import convert

# --- إعداد Flask للبقاء متيقظاً ---
app = Flask(__name__)

@app.route('/')
def home():
    return "Bot is alive!"

# --- إعداد قاعدة البيانات MongoDB ---
MONGO_URI = os.environ.get("MONGO_URI")
BOT_TOKEN = os.environ.get("BOT_TOKEN")

if not MONGO_URI:
    raise ValueError("❌ MONGO_URI environment variable is not set!")
if not BOT_TOKEN:
    raise ValueError("❌ BOT_TOKEN environment variable is not set!")

client = MongoClient(MONGO_URI)
db = client['book_club_db']
collection = db['attendance']

# معرف صاحب البوت — الوحيد الذي يمكنه استخدام /stats
BOT_OWNER_ID = 1164331021


# --- دوال قاعدة البيانات ---
def load_data(chat_id):
    doc = collection.find_one({"_id": str(chat_id)})
    if doc:
        return {
            "readers":  doc.get("readers", []),
            "listeners": doc.get("listeners", [])
        }
    return {"readers": [], "listeners": []}


def save_data(chat_id, new_data, title=None):
    fields = {
        "readers":     new_data["readers"],
        "listeners":   new_data["listeners"],
        "last_active": datetime.now(timezone.utc)
    }
    if title:
        fields["title"] = title
    collection.update_one(
        {"_id": str(chat_id)},
        {"$set": fields},
        upsert=True
    )


def update_meta(chat_id, title):
    """Update last_active and title without changing readers/listeners."""
    collection.update_one(
        {"_id": str(chat_id)},
        {"$set": {"last_active": datetime.now(timezone.utc), "title": title}},
        upsert=True
    )


def find_user_in_list(user_list, user_id):
    for user in user_list:
        if user["id"] == str(user_id):
            return user
    return None


def remove_user_from_list(user_list, user_id):
    return [u for u in user_list if u["id"] != str(user_id)]


# --- دوال التاريخ ---
HIJRI_MONTHS = [
    "محرم", "صفر", "ربيع الأول", "ربيع الآخر",
    "جمادى الأولى", "جمادى الآخرة", "رجب", "شعبان",
    "رمضان", "شوال", "ذو القعدة", "ذو الحجة"
]
GREGORIAN_MONTHS = [
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"
]
WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]

def get_date_header():
    today = datetime.now()
    hijri = convert.Gregorian(today.year, today.month, today.day).to_hijri()
    weekday = WEEKDAYS[today.weekday()]
    g_month = GREGORIAN_MONTHS[today.month - 1]
    h_month = HIJRI_MONTHS[hijri.month - 1]
    gregorian_str = f"{weekday} {today.day} {g_month} {today.year}"
    hijri_str     = f"{hijri.day} {h_month} {hijri.year}"
    return f"📅 {gregorian_str}\n🌙 {hijri_str}"

def format_last_active(dt):
    """Return a human-readable Arabic relative time string."""
    if not dt:
        return "لم يُستخدم بعد"
    now = datetime.now(timezone.utc)
    diff = now - dt
    seconds = int(diff.total_seconds())
    if seconds < 60:
        return "منذ لحظات"
    elif seconds < 3600:
        return f"منذ {seconds // 60} دقيقة"
    elif seconds < 86400:
        return f"منذ {seconds // 3600} ساعة"
    elif seconds < 172800:
        return "أمس"
    else:
        return f"منذ {seconds // 86400} يوم"


# --- إعداد البوت ---
bot = telebot.TeleBot(BOT_TOKEN)


def build_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_read   = types.InlineKeyboardButton("📖 دوري في القراءة", callback_data="join_readers")
    btn_listen = types.InlineKeyboardButton("🎧 أنا مستمع فقط",  callback_data="join_listeners")
    btn_done   = types.InlineKeyboardButton("✅ قرأت",             callback_data="mark_done")
    btn_remove = types.InlineKeyboardButton("❌ إزالة اسمي",      callback_data="remove_me")
    btn_reset  = types.InlineKeyboardButton("🔄 إعادة ضبط (للمسؤولين)", callback_data="reset_all")
    markup.add(btn_read, btn_listen)
    markup.add(btn_done, btn_remove)
    markup.add(btn_reset)
    return markup


def render_list_text(data):
    text = f"{get_date_header()}\n"
    text += "―――――――――――――――\n"
    text += "📝 **قائمة الأدوار**\n\n"

    text += "📖 **ترتيب القراءة:**\n"
    if not data["readers"]:
        text += "_لا يوجد أحد في القائمة حالياً_\n"
    else:
        for i, user in enumerate(data["readers"], 1):
            done_mark = "✅ " if user.get("done") else ""
            text += f"{i}. {done_mark}{user['name']}\n"
        done_count = sum(1 for u in data["readers"] if u.get("done"))
        text += f"_العدد: {len(data['readers'])} | قرأ: {done_count}_\n"

    text += "\n🎧 **المستمعون:**\n"
    if data["listeners"]:
        text += "، ".join(u["name"] for u in data["listeners"])
        text += f"\n_العدد: {len(data['listeners'])}_"
    else:
        text += "_لا يوجد_"

    text += "\n\n_تم التحديث ☁️_"
    return text


# --- مراقبة إضافة البوت أو طرده ---
@bot.my_chat_member_handler()
def status_update(update):
    chat_id    = update.chat.id
    chat_title = update.chat.title
    status     = update.new_chat_member.status

    if status in ['member', 'administrator']:
        print(f"➕ تم إضافة البوت لمجموعة: {chat_title} (ID: {chat_id})")
        if not collection.find_one({"_id": str(chat_id)}):
            save_data(chat_id, {"readers": [], "listeners": []}, title=chat_title)
        else:
            update_meta(chat_id, chat_title)

    elif status in ['left', 'kicked']:
        print(f"❌ تم إزالة البوت من مجموعة: {chat_title} (ID: {chat_id})")


# --- أوامر البوت ---
@bot.message_handler(commands=['start', 'list'])
def send_welcome(message):
    chat_id    = message.chat.id
    chat_title = getattr(message.chat, 'title', None) or message.chat.first_name

    if not collection.find_one({"_id": str(chat_id)}):
        print(f"🔍 تم رصد مجموعة قديمة: {chat_title} (ID: {chat_id})")
        save_data(chat_id, {"readers": [], "listeners": []}, title=chat_title)
    else:
        update_meta(chat_id, chat_title)

    data = load_data(chat_id)
    bot.send_message(chat_id, render_list_text(data), reply_markup=build_menu(), parse_mode='Markdown')


@bot.message_handler(commands=['help'])
def send_help(message):
    help_text = (
        "📚 **مرحباً بك في بوت قائمة القراءة!**\n\n"
        "هذا البوت يساعد على تنظيم أدوار القراءة الجماعية.\n\n"
        "🔘 **الأزرار:**\n"
        "• 📖 *دوري في القراءة* — سجّل اسمك في قائمة القراء\n"
        "• 🎧 *أنا مستمع فقط* — سجّل نفسك كمستمع\n"
        "• ✅ *قرأت* — ضع علامة أنك أنهيت دورك في القراءة\n"
        "• ❌ *إزالة اسمي* — احذف اسمك من القائمة\n\n"
        "📋 **الأوامر:**\n"
        "• /list — عرض القائمة الحالية\n"
        "• /help — عرض هذه الرسالة\n\n"
        "📢 **للمسؤولين فقط:**\n"
        "• 🔄 زر إعادة الضبط — يمسح القائمة كاملاً\n"
        "• /announce `رسالتك` — إرسال إشعار لجميع المسجلين"
    )
    bot.send_message(message.chat.id, help_text, parse_mode='Markdown')


@bot.message_handler(commands=['announce'])
def announce(message):
    chat_id     = message.chat.id
    user_id     = message.from_user.id
    user_status = bot.get_chat_member(chat_id, user_id).status

    if user_status not in ['administrator', 'creator']:
        bot.reply_to(message, "❌ هذا الأمر للمسؤولين فقط!")
        return

    data      = load_data(chat_id)
    all_users = data["readers"] + data["listeners"]

    if not all_users:
        bot.reply_to(message, "ℹ️ لا يوجد أحد مسجل في القائمة حالياً.")
        return

    mentions = " ".join(
        f"[{u['name']}](tg://user?id={u['id']})"
        for u in all_users if not u["id"].startswith("legacy_")
    )

    if not mentions:
        bot.reply_to(message, "ℹ️ لا يوجد أحد يمكن تاغه حالياً.")
        return

    bot.send_message(chat_id, f"👥 {mentions}", parse_mode='Markdown')


@bot.message_handler(commands=['broadcast'])
def broadcast(message):
    if message.from_user.id != BOT_OWNER_ID:
        bot.reply_to(message, "❌ هذا الأمر لصاحب البوت فقط!")
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        bot.reply_to(message, "⚠️ يرجى كتابة الرسالة بعد الأمر.\nمثال: /broadcast تم تحديث البوت!")
        return

    text      = parts[1].strip()
    all_docs  = list(collection.find())
    success   = 0
    failed    = 0

    for doc in all_docs:
        try:
            bot.send_message(int(doc["_id"]), f"📣 {text}")
            success += 1
            threading.Event().wait(0.05)  # تأخير بسيط لتجنب حظر تيليغرام
        except Exception:
            failed += 1

    bot.reply_to(message, f"✅ تم الإرسال!\n\n📨 نجح: {success}\n❌ فشل: {failed}")


@bot.message_handler(commands=['stats'])
def send_stats(message):
    # متاح لصاحب البوت فقط — في أي مكان (مجموعة أو خاص)
    if message.from_user.id != BOT_OWNER_ID:
        bot.reply_to(message, "❌ هذا الأمر لصاحب البوت فقط!")
        return

    try:
        all_docs = list(collection.find())

        if not all_docs:
            bot.reply_to(message, "ℹ️ لا توجد مجموعات مسجلة بعد.")
            return

        all_docs.sort(
            key=lambda d: d.get("last_active") or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True
        )

        text = "📊 **إحصائيات البوت**\n"
        text += f"المجموعات المسجلة: {len(all_docs)}\n"
        text += "―――――――――――――――\n\n"

        for i, doc in enumerate(all_docs, 1):
            raw_title   = doc.get("title") or f"ID: {doc['_id']}"
            title       = raw_title.replace('_', '\_').replace('*', '\*').replace('[', '\[').replace('`', '\`')
            readers     = len(doc.get("readers", []))
            listeners   = len(doc.get("listeners", []))
            last_active = doc.get("last_active")
            last_str    = format_last_active(last_active)

            text += f"{i}. **{title}**\n"
            text += f"   📖 {readers} قارئ | 🎧 {listeners} مستمع\n"
            text += f"   🕐 {last_str}\n\n"

        bot.send_message(message.chat.id, text, parse_mode='Markdown')

    except Exception as e:
        print(f"⚠️ خطأ في /stats: {e}")
        bot.reply_to(message, f"⚠️ حدث خطأ: {e}")


# --- معالج الأزرار ---
@bot.callback_query_handler(func=lambda call: True)
def handle_buttons(call):
    chat_id    = call.message.chat.id
    user_id    = call.from_user.id
    user_name  = call.from_user.first_name
    chat_title = getattr(call.message.chat, 'title', None) or user_name
    user_obj   = {"id": str(user_id), "name": user_name, "done": False}

    data         = load_data(chat_id)
    action_taken = False

    if call.data == "reset_all":
        user_status = bot.get_chat_member(chat_id, user_id).status
        if user_status in ['administrator', 'creator']:
            data = {"readers": [], "listeners": []}
            action_taken = True
            bot.answer_callback_query(call.id, "✅ تم مسح القائمة!")
        else:
            bot.answer_callback_query(call.id, "❌ هذا الزر للمسؤولين فقط!", show_alert=True)
            return

    elif call.data == "join_readers":
        if find_user_in_list(data["readers"], user_id):
            bot.answer_callback_query(call.id, "📖 أنت مسجل بالفعل في قائمة القراءة!")
            return
        data["listeners"] = remove_user_from_list(data["listeners"], user_id)
        data["readers"].append(user_obj)
        action_taken = True

    elif call.data == "join_listeners":
        if find_user_in_list(data["listeners"], user_id):
            bot.answer_callback_query(call.id, "🎧 أنت مسجل بالفعل كمستمع!")
            return
        data["readers"] = remove_user_from_list(data["readers"], user_id)
        data["listeners"].append(user_obj)
        action_taken = True

    elif call.data == "mark_done":
        user = find_user_in_list(data["readers"], user_id)
        if not user:
            bot.answer_callback_query(call.id, "⚠️ أنت لست في قائمة القراءة!", show_alert=True)
            return
        if user.get("done"):
            bot.answer_callback_query(call.id, "✅ لقد سجّلت قراءتك بالفعل!")
            return
        user["done"] = True
        action_taken = True
        bot.answer_callback_query(call.id, "✅ تم تسجيل قراءتك، بارك الله فيك!")

    elif call.data == "remove_me":
        in_readers   = find_user_in_list(data["readers"], user_id)
        in_listeners = find_user_in_list(data["listeners"], user_id)
        if not in_readers and not in_listeners:
            bot.answer_callback_query(call.id, "ℹ️ اسمك غير موجود في أي قائمة.")
            return
        data["readers"]   = remove_user_from_list(data["readers"], user_id)
        data["listeners"] = remove_user_from_list(data["listeners"], user_id)
        action_taken = True

    if action_taken:
        save_data(chat_id, data, title=chat_title)
        try:
            bot.edit_message_text(
                render_list_text(data),
                chat_id,
                call.message.id,
                reply_markup=build_menu(),
                parse_mode='Markdown'
            )
        except Exception as e:
            print(f"⚠️ خطأ في تحديث الرسالة: {e}")


if __name__ == "__main__":
    threading.Thread(target=bot.infinity_polling, daemon=True).start()
    print("🤖 البوت يعمل الآن...")
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)
