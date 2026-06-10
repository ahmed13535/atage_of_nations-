import random
import time
import logging
import aiosqlite
from telegram import Update
from telegram.ext import ContextTypes
from database import get_all_users, update_user, get_buildings, get_user_by_country
from config import DB_PATH

logger = logging.getLogger(__name__)

# ================================ أنواع الكوارث الموسّعة ================================
DISASTERS = [
    {
        "id": "earthquake",
        "name": "زلزال مدمر",
        "emoji": "🌋",
        "description": "هزت الأرض بقوة، دمرت البنية التحتية وأوقعت خسائر فادحة.",
        "severity": "🔴 عالي",
        "effects": [
            {"type": "gold",     "ratio": -0.10},
            {"type": "soldiers", "ratio": -0.05},
        ],
    },
    {
        "id": "hurricane",
        "name": "إعصار عاتٍ",
        "emoji": "🌀",
        "description": "رياح إعصارية دمرت المحاصيل وشلّت محطات الطاقة.",
        "severity": "🟠 متوسط",
        "effects": [
            {"type": "food",   "ratio": -0.18},
            {"type": "energy", "ratio": -0.12},
            {"type": "soldiers", "ratio": -0.03},
        ],
    },
    {
        "id": "wildfire",
        "name": "حرائق ضخمة",
        "emoji": "🔥",
        "description": "حرائق هائلة التهمت الغابات والمزارع والمخازن.",
        "severity": "🟠 متوسط",
        "effects": [
            {"type": "food", "ratio": -0.20},
            {"type": "gold", "ratio": -0.06},
        ],
    },
    {
        "id": "flood",
        "name": "فيضانات عارمة",
        "emoji": "🌊",
        "description": "ارتفاع فجائي لمنسوب الأنهار أغرق الأراضي الزراعية.",
        "severity": "🟠 متوسط",
        "effects": [
            {"type": "food",   "ratio": -0.15},
            {"type": "energy", "ratio": -0.08},
            {"type": "gold",   "ratio": -0.05},
        ],
    },
    {
        "id": "famine",
        "name": "مجاعة حادة",
        "emoji": "🍂",
        "description": "شحّ الغذاء وأضعف الروح المعنوية وفتك بصفوف الجيش.",
        "severity": "🔴 عالي",
        "effects": [
            {"type": "food",     "ratio": -0.28},
            {"type": "morale",   "fixed": -10},
            {"type": "soldiers", "ratio": -0.06},
        ],
    },
    {
        "id": "plague",
        "name": "وباء فتّاك",
        "emoji": "🦠",
        "description": "وباء خطير فتك بالجيش وشلّ الاقتصاد.",
        "severity": "🔴 عالي",
        "effects": [
            {"type": "soldiers", "ratio": -0.15},
            {"type": "morale",   "fixed": -12},
            {"type": "food",     "ratio": -0.05},
        ],
    },
    {
        "id": "economic_crisis",
        "name": "انهيار اقتصادي",
        "emoji": "📉",
        "description": "تدهور مفاجئ في الأسواق المالية وانهيار الإيرادات.",
        "severity": "🔴 عالي",
        "effects": [
            {"type": "gold", "ratio": -0.28},
        ],
    },
    {
        "id": "revolution",
        "name": "اضطرابات شعبية",
        "emoji": "✊",
        "description": "ثورة شعبية أشعلت المدن وأجبرت على إنفاق طارئ.",
        "severity": "🔴 عالي",
        "effects": [
            {"type": "morale", "fixed": -15},
            {"type": "gold",   "ratio": -0.08},
        ],
    },
    {
        "id": "blizzard",
        "name": "عاصفة ثلجية قارسة",
        "emoji": "❄️",
        "description": "تساقط كثيف للثلوج مع صقيع شديد شلّ الحركة والإنتاج.",
        "severity": "🟡 منخفض",
        "effects": [
            {"type": "energy",   "ratio": -0.20},
            {"type": "soldiers", "ratio": -0.07},
            {"type": "food",     "ratio": -0.10},
        ],
    },
    {
        "id": "military_desertion",
        "name": "تمرد وفرار عسكري",
        "emoji": "⚔️",
        "description": "فرار جماعي من الثكنات وتمرد في صفوف الجيش.",
        "severity": "🔴 عالي",
        "effects": [
            {"type": "soldiers", "ratio": -0.18},
            {"type": "morale",   "fixed": -8},
        ],
    },
    {
        "id": "spy_leak",
        "name": "اختراق مخابراتي",
        "emoji": "🕵️",
        "description": "تسريب معلومات حساسة أفضى إلى خسائر اقتصادية.",
        "severity": "🟡 منخفض",
        "effects": [
            {"type": "gold", "ratio": -0.08},
        ],
    },
    {
        "id": "golden_harvest",
        "name": "موسم وفرة استثنائي",
        "emoji": "🌟",
        "description": "موسم بركة وخير عمّ البلاد، وفرة في كل شيء!",
        "severity": "🟢 إيجابي",
        "effects": [
            {"type": "food",   "ratio":  0.22},
            {"type": "gold",   "ratio":  0.05},
            {"type": "morale", "fixed":  8},
        ],
    },
    {
        "id": "tech_boom",
        "name": "طفرة تقنية",
        "emoji": "⚡",
        "description": "اكتشاف تقني ضخم رفع كفاءة الطاقة والإنتاج الاقتصادي.",
        "severity": "🟢 إيجابي",
        "effects": [
            {"type": "energy", "ratio":  0.20},
            {"type": "gold",   "ratio":  0.04},
        ],
    },
    {
        "id": "military_parade",
        "name": "عرض عسكري مهيب",
        "emoji": "🎖️",
        "description": "عرض عسكري ضخم رفع الروح المعنوية وعزّز صفوف الجيش!",
        "severity": "🟢 إيجابي",
        "effects": [
            {"type": "morale",   "fixed":  12},
            {"type": "soldiers", "ratio":  0.05},
        ],
    },
]

def _fmt_bar(ratio: float, length: int = 8) -> str:
    filled = max(0, min(length, int(ratio * length)))
    return "█" * filled + "░" * (length - filled)

async def _apply_and_format(user: dict, disaster: dict) -> tuple[dict, list[str]]:
    changes = {}
    lines = []
    positive = disaster["severity"].startswith("🟢")

    for eff in disaster["effects"]:
        t = eff["type"]
        if t == "gold":
            base = int(user["gold"] * abs(eff["ratio"]))
            if eff["ratio"] < 0:
                changes["gold"] = max(0, user["gold"] - base)
                lines.append(f"💰 ذهب: `-{base:,.0f} ¥`")
            else:
                changes["gold"] = user["gold"] + base
                lines.append(f"💰 ذهب: `+{base:,.0f} ¥`")

        elif t == "food":
            base = int(user["food"] * abs(eff["ratio"]))
            if eff["ratio"] < 0:
                changes["food"] = max(0, user["food"] - base)
                lines.append(f"🌾 غذاء: `-{base:,}`")
            else:
                changes["food"] = user["food"] + base
                lines.append(f"🌾 غذاء: `+{base:,}`")

        elif t == "energy":
            base = int(user["energy"] * abs(eff["ratio"]))
            if eff["ratio"] < 0:
                changes["energy"] = max(0, user["energy"] - base)
                lines.append(f"⚡ طاقة: `-{base:,}`")
            else:
                changes["energy"] = user["energy"] + base
                lines.append(f"⚡ طاقة: `+{base:,}`")

        elif t == "soldiers":
            base = int(user["soldiers"] * abs(eff["ratio"]))
            if eff["ratio"] < 0:
                changes["soldiers"] = max(0, user["soldiers"] - base)
                lines.append(f"👥 جنود: `-{base:,}`")
            else:
                changes["soldiers"] = user["soldiers"] + base
                lines.append(f"👥 جنود: `+{base:,}`")

        elif t == "morale":
            delta = eff.get("fixed", 0)
            new_morale = max(20, min(100, user["morale"] + delta))
            changes["morale"] = new_morale
            icon = "📈" if delta >= 0 else "📉"
            lines.append(f"{icon} معنويات: `{new_morale}%` ({'+'if delta>=0 else ''}{delta})")

    if changes:
        await update_user(user["user_id"], **changes)

    return changes, lines

async def _log_disaster_db(disaster_name: str, country: str, effects: str):
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "INSERT OR IGNORE INTO disaster_log (disaster_type, affected_country, effect, timestamp) VALUES (?,?,?,?)",
                (disaster_name, country, effects, int(time.time()))
            )
            await db.commit()
    except Exception as e:
        logger.warning(f"تسجيل كارثة: {e}")

# ======================== كارثة عشوائية (تُستدعى من game_loop) ========================
async def trigger_random_disaster(context: ContextTypes.DEFAULT_TYPE):
    users = await get_all_users()
    if not users:
        return

    active = [u for u in users if not u.get("is_frozen") and not u.get("is_banned") and u.get("soldiers", 0) > 0]
    if not active:
        active = users

    target = random.choice(active)
    disaster = random.choice(DISASTERS)

    _, effect_lines = await _apply_and_format(target, disaster)
    effects_str = " | ".join(effect_lines)
    await _log_disaster_db(disaster["name"], target["country"], effects_str)

    effects_text = "\n".join(f"  • {l}" for l in effect_lines) if effect_lines else "  • تأثير خفيف"
    positive = disaster["severity"].startswith("🟢")
    header = "🎉 *حدث استثنائي في عصر الأمم!*" if positive else "⚠️ *كارثة في عصر الأمم!*"
    sep = "━━━━━━━━━━━━━━━━━━━━━"

    player_msg = (
        f"{sep}\n"
        f"{disaster['emoji']} *{disaster['name']}* — {disaster['severity']}\n"
        f"🌍 *دولتك `{target['country']}` متأثرة!*\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"📢 _{disaster['description']}_\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"📊 *التأثيرات:*\n{effects_text}\n"
        f"{sep}"
    )

    try:
        await context.bot.send_message(target["user_id"], player_msg, parse_mode="Markdown")
    except Exception:
        pass

    group_msg = (
        f"{header}\n"
        f"{disaster['emoji']} *{disaster['name']}* ضربت `{target['country']}`\n"
        f"_{disaster['description']}_"
    )
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT group_id FROM active_groups") as cur:
                groups = await cur.fetchall()
        for (gid,) in groups:
            try:
                await context.bot.send_message(gid, group_msg, parse_mode="Markdown")
            except Exception:
                pass
    except Exception:
        pass

# ======================== كارثة موجهة (للأدمن) ========================
async def targeted_disaster_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from handlers.admin import is_admin
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("🚫 *هذا الأمر للأدمن فقط.*", parse_mode="Markdown")
        return

    args = context.args

    # عرض قائمة الكوارث بدون معامل
    if not args:
        lines = [
            f"  {d['emoji']} `{d['id']}` — *{d['name']}* {d['severity']}"
            for d in DISASTERS
        ]
        await update.message.reply_text(
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌪️ *الكوارث المتاحة:*\n" + "\n".join(lines) + "\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 *الاستخدام:*\n"
            f"• `تسريع الكوارث [id] [دولة]` — كارثة محددة\n"
            f"• `تسريع الكوارث عشوائي` — عشوائي",
            parse_mode="Markdown"
        )
        return

    if args[0] == "عشوائي":
        await trigger_random_disaster(context)
        await update.message.reply_text("✅ *تم تشغيل كارثة عشوائية.*", parse_mode="Markdown")
        return

    disaster_id = args[0]
    disaster = next((d for d in DISASTERS if d["id"] == disaster_id), None)
    if not disaster:
        await update.message.reply_text(f"❌ *كارثة `{disaster_id}` غير معروفة.*", parse_mode="Markdown")
        return

    if len(args) >= 2:
        target_country = " ".join(args[1:])
        target = await get_user_by_country(target_country)
        if not target:
            await update.message.reply_text(f"❌ *الدولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
            return
    else:
        users = await get_all_users()
        if not users:
            await update.message.reply_text("❌ *لا يوجد لاعبون.*", parse_mode="Markdown")
            return
        target = random.choice(users)

    _, effect_lines = await _apply_and_format(target, disaster)
    effects_text = "\n".join(f"  • {l}" for l in effect_lines) or "  • لا تأثيرات"

    result_msg = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚡ *تم تشغيل {disaster['emoji']} {disaster['name']}*\n"
        f"🌍 *الدولة:* `{target['country']}`\n"
        f"📊 *التأثيرات:*\n{effects_text}\n"
        f"━━━━━━━━━━━━━━━━━━━━━"
    )
    await update.message.reply_text(result_msg, parse_mode="Markdown")

    try:
        await context.bot.send_message(
            target["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"{disaster['emoji']} *{disaster['name']}* — {disaster['severity']}\n"
            f"📢 _{disaster['description']}_\n"
            f"📊 *التأثيرات:*\n{effects_text}\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
    except Exception:
        pass
