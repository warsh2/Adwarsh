import telebot
from telebot import types
import os
import threading
from flask import Flask
from pymongo import MongoClient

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


def load_data(chat_id):
    """Load readers and listeners for a specific group."""
    doc = collection.find_one({"_id": str(chat_id)})
    if doc:
        return {
            "readers": doc.get("readers", []),      # [{"id": "123", "name": "أحمد"}, ...]
            "listeners": doc.get("listeners", [])   # [{"id": "456", "name": "سارة"}, ...]
        }
    return {"readers": [], "listeners": []}


def save_data(chat_id, new_data):
    """Save readers and listeners for a specific group."""
    collection.update_one(
        {"_id": str(chat_id)},
        {"$set": {"readers": new_data["readers"], "listeners": new_data["listeners"]}},
        upsert=True
    )


def find_user_in_list(user_list, user_id):
    """Return the user dict if user_id exists in the list, else None."""
    for user in user_list:
        if user["id"] == str(user_id):
            return user
    return None


def remove_user_from_list(user_list, user_id):
    """Remove a user by ID from a list and return the new list."""
    return [u for u in user_list if u["id"] != str(user_id)]


# --- إعداد البوت ---
bot = telebot.TeleBot(BOT_TOKEN)


def build_menu():
    markup = types.InlineKeyboardMarkup(row_width=1)
    btn_read    = types.InlineKeyboardButton("📖 دوري في القراءة",               callback_data="join_readers")
    btn_listen  = types.InlineKeyboardButton("🎧 أنا مستمع فقط",                callback_data="join_listeners")
    btn_remove  = types.InlineKeyboardButton("❌ إزالة اسمي",                    callback_data="remove_me")
    btn_reset   = types.InlineKeyboardButton("🔄 إعادة ضبط القائمة (للمسؤولين)", callback_data="reset_all")
    markup.add(btn_read, btn_listen, btn_remove, btn_reset)
    return markup


def render_list_text(data):
    text = "📝 **قائمة الأدوار**\n\n"
    text += "📖 **ترتيب القراءة:**\n"
    if not data["readers"]:
        text += "_لا يوجد أحد في القائمة حالياً_\n"
    else:
        for i, user in enumerate(data["readers"], 1):
            text += f"{i}. {user['name']}\n"

    text += "\n🎧 **المستمعون:**\n"
    if data["listeners"]:
        text += "، ".join(u["name"] for u in data["listeners"])
    else:
        text += "_لا يوجد_"

    text += "\n\n_تم التحديث الآن من السحابة ☁️_"
    return text


# --- مراقبة إضافة البوت أو طرده من المجموعات ---
@bot.my_chat_member_handler()
def status_update(update):
    chat_id = update.chat.id
    chat_title = update.chat.title
    status = update.new_chat_member.status

    if status in ['member', 'administrator']:
        print(f"➕ تم إضافة البوت لمجموعة: {chat_title} (ID: {chat_id})")
        if not collection.find_one({"_id": str(chat_id)}):
            save_data(chat_id, {"readers": [], "listeners": []})

    elif status in ['left', 'kicked']:
        print(f"❌ تم إزالة البوت من مجموعة: {chat_title} (ID: {chat_id})")
        # اختياري: حذف بيانات المجموعة عند الطرد
        # collection.delete_one({"_id": str(chat_id)})


@bot.message_handler(commands=['start', 'list'])
def send_welcome(message):
    chat_id = message.chat.id

    # تسجيل المجموعات القديمة تلقائياً
    if not collection.find_one({"_id": str(chat_id)}):
        print(f"🔍 تم رصد مجموعة قديمة نشطة: {message.chat.title} (ID: {chat_id})")
        save_data(chat_id, {"readers": [], "listeners": []})

    data = load_data(chat_id)
    bot.send_message(chat_id, render_list_text(data), reply_markup=build_menu(), parse_mode='Markdown')


@bot.callback_query_handler(func=lambda call: True)
def handle_buttons(call):
    chat_id   = call.message.chat.id
    user_id   = call.from_user.id
    user_name = call.from_user.first_name
    user_obj  = {"id": str(user_id), "name": user_name}

    data = load_data(chat_id)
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
            # المستخدم مسجل بالفعل كقارئ
            bot.answer_callback_query(call.id, "📖 أنت مسجل بالفعل في قائمة القراءة!")
            return
        # نقله من المستمعين إن كان موجوداً
        data["listeners"] = remove_user_from_list(data["listeners"], user_id)
        data["readers"].append(user_obj)
        action_taken = True

    elif call.data == "join_listeners":
        if find_user_in_list(data["listeners"], user_id):
            # المستخدم مسجل بالفعل كمستمع
            bot.answer_callback_query(call.id, "🎧 أنت مسجل بالفعل كمستمع!")
            return
        # نقله من القراء إن كان موجوداً
        data["readers"] = remove_user_from_list(data["readers"], user_id)
        data["listeners"].append(user_obj)
        action_taken = True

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
        save_data(chat_id, data)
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
