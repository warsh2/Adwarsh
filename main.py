import telebot
from telebot import types
import os
import threading
from flask import Flask
from pymongo import MongoClient

# --- إعداد Flask للبقاء متيقظاً ---
app = Flask(__name__)
@app.route('/')
def home(): return "Bot is alive!"

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)

# --- إعداد قاعدة البيانات MongoDB ---
MONGO_URI = os.environ.get("MONGO_URI", "رابط_مونجو_هنا")
client = MongoClient(MONGO_URI)
db = client['book_club_db']
collection = db['attendance']

# نمرر معرف المجموعة (chat_id) لجلب بيانات هذه المجموعة فقط
def load_data(chat_id):
    doc = collection.find_one({"_id": str(chat_id)})
    if doc:
        return {"readers": doc.get("readers", []), "listeners": doc.get("listeners", [])}
    return {"readers": [], "listeners": []}

# نمرر معرف المجموعة وحفظ البيانات بناءً عليه
def save_data(chat_id, new_data):
    collection.update_one(
        {"_id": str(chat_id)},
        {"$set": {"readers": new_data["readers"], "listeners": new_data["listeners"]}},
        upsert=True
    )

# --- إعداد البوت ---
API_TOKEN = os.environ.get("BOT_TOKEN", "توكن_البوت_هنا")
bot = telebot.TeleBot(API_TOKEN)

def build_menu():
    markup = types.InlineKeyboardMarkup(row_width=1)
    btn_read = types.InlineKeyboardButton("📖 دوري في القراءة", callback_data="join_readers")
    btn_listen = types.InlineKeyboardButton("🎧 أنا مستمع فقط", callback_data="join_listeners")
    btn_remove = types.InlineKeyboardButton("❌ إزالة اسمي", callback_data="remove_me")
    btn_reset = types.InlineKeyboardButton("🔄 إعادة ضبط القائمة (للمسؤولين)", callback_data="reset_all")
    markup.add(btn_read, btn_listen, btn_remove, btn_reset)
    return markup

def render_list_text(data):
    text = "📝 **قائمة الأدوار**\n\n"
    text += "📖 **ترتيب القراءة:**\n"
    if not data["readers"]:
        text += "_لا يوجد أحد في القائمة حالياً_\n"
    else:
        for i, name in enumerate(data["readers"], 1):
            text += f"{i}. {name}\n"
    
    text += "\n🎧 **المستمعون:**\n"
    text += "، ".join(data["listeners"]) if data["listeners"] else "_لا يوجد_"
    text += "\n\n_تم التحديث الآن من السحابة ☁️_"
    return text

# --- مراقبة إضافة البوت أو طرده من المجموعات ---
@bot.my_chat_member_handler()
def status_update(update):
    chat_id = update.chat.id
    chat_title = update.chat.title
    status = update.new_chat_member.status

    # إذا تم إضافة البوت إلى مجموعة جديدة كعضو أو مسؤول
    if status in ['member', 'administrator']:
        print(f"➕ تم إضافة البوت لمجموعة: {chat_title} (ID: {chat_id})")
        # نتحقق إذا كانت المجموعة لها مستند مسبقاً، إذا لا ننشئ لها قائمة فارغة
        if not collection.find_one({"_id": str(chat_id)}):
            save_data(chat_id, {"readers": [], "listeners": []})
            
    # إذا تم طرد البوت أو غادر المجموعة
    elif status in ['left', 'kicked']:
        print(f"❌ تم إزالة البوت من مجموعة: {chat_title} (ID: {chat_id})")
        # اختياري: يمكنك حذف بيانات المجموعة إذا تم طرده لتوفير مساحة
        # collection.delete_one({"_id": str(chat_id)})

@bot.message_handler(commands=['start', 'list'])
def send_welcome(message):
    chat_id = message.chat.id  # جلب معرف المجموعة الحالية
    
    # [مهم للمجموعات القديمة]: التحقق التلقائي إذا كانت المجموعة غير مسجلة بالداتابيز مسبقاً
    if not collection.find_one({"_id": str(chat_id)}):
        print(f"🔍 تم رصد مجموعة قديمة نشطة: {message.chat.title} (ID: {chat_id})")
        save_data(chat_id, {"readers": [], "listeners": []})

    data = load_data(chat_id)
    bot.send_message(chat_id, render_list_text(data), reply_markup=build_menu(), parse_mode='Markdown')

@bot.callback_query_handler(func=lambda call: True)
def handle_buttons(call):
    chat_id = call.message.chat.id  # جلب معرف المجموعة من الزر المضغوط
    user_id = call.from_user.id
    user_name = call.from_user.first_name
    data = load_data(chat_id)
    action_taken = False

    if call.data == "reset_all":
        user_status = bot.get_chat_member(chat_id, user_id).status
        if user_status in ['administrator', 'creator']:
            data = {"readers": [], "listeners": []}
            action_taken = True
            bot.answer_callback_query(call.id, "تم مسح القائمة!")
        else:
            bot.answer_callback_query(call.id, "❌ للمسؤولين فقط!", show_alert=True)
            return

    elif call.data == "join_readers":
        if user_name not in data["readers"]:
            if user_name in data["listeners"]: data["listeners"].remove(user_name)
            data["readers"].append(user_name)
            action_taken = True
            
    elif call.data == "join_listeners":
        if user_name not in data["listeners"]:
            if user_name in data["readers"]: data["readers"].remove(user_name)
            data["listeners"].append(user_name)
            action_taken = True

    elif call.data == "remove_me":
        if user_name in data["readers"]: data["readers"].remove(user_name)
        if user_name in data["listeners"]: data["listeners"].remove(user_name)
        action_taken = True

    if action_taken:
        save_data(chat_id, data)
        try:
            bot.edit_message_text(render_list_text(data), chat_id, call.message.id, reply_markup=build_menu(), parse_mode='Markdown')
        except: pass

if __name__ == "__main__":
    threading.Thread(target=run_flask, daemon=True).start()
    bot.infinity_polling()
