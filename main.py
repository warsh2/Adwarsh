"""
سكريبت ترحيل البيانات - يُشغَّل مرة واحدة فقط
يحوّل البيانات القديمة (أسماء نصية فقط) إلى الصيغة الجديدة (id + name)

⚠️  شغّله قبل رفع الكود الجديد على Render
"""

from pymongo import MongoClient
import os

MONGO_URI = os.environ.get("MONGO_URI", "ضع_رابط_مونجو_هنا")
client = MongoClient(MONGO_URI)
db = client['book_club_db']
collection = db['attendance']

def migrate():
    all_docs = list(collection.find())

    if not all_docs:
        print("✅ لا توجد بيانات للترحيل.")
        return

    migrated = 0

    for doc in all_docs:
        chat_id = doc["_id"]
        readers   = doc.get("readers", [])
        listeners = doc.get("listeners", [])

        # نتحقق إذا كانت البيانات بالصيغة القديمة (نص عادي)
        # الصيغة القديمة: ["أحمد", "سارة"]
        # الصيغة الجديدة: [{"id": "unknown", "name": "أحمد"}, ...]

        new_readers = []
        for r in readers:
            if isinstance(r, str):
                # بيانات قديمة - نحتفظ بالاسم ونضع id مؤقت
                new_readers.append({"id": f"legacy_{r}", "name": r})
            else:
                # بيانات جديدة بالفعل - نتركها كما هي
                new_readers.append(r)

        new_listeners = []
        for l in listeners:
            if isinstance(l, str):
                new_listeners.append({"id": f"legacy_{l}", "name": l})
            else:
                new_listeners.append(l)

        # نحدّث فقط إذا تغير شيء
        if new_readers != readers or new_listeners != listeners:
            collection.update_one(
                {"_id": chat_id},
                {"$set": {"readers": new_readers, "listeners": new_listeners}}
            )
            print(f"✅ تم ترحيل بيانات المجموعة: {chat_id}")
            migrated += 1
        else:
            print(f"⏭️  المجموعة {chat_id} محدّثة بالفعل، تم تخطيها.")

    print(f"\n🎉 اكتمل الترحيل! تم تحديث {migrated} مجموعة.")
    print("⚠️  ملاحظة: المستخدمون القدامى سيظهر اسمهم بشكل صحيح لكن")
    print("    لن يتمكنوا من إزالة أنفسهم إلا بعد إعادة التسجيل مرة واحدة.")

if __name__ == "__main__":
    migrate()
