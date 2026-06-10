import json
import time
import aiosqlite
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
from database import (
    get_user, get_alliance_by_name, get_alliance_by_member,
    create_alliance, add_member_to_alliance, remove_member_from_alliance,
    delete_alliance, get_user_by_country, get_all_users, add_gold, update_user,
    deduct_gold
)
from config import ADMIN_IDS, DB_PATH

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

# ======================== رتب الأعضاء ========================
ROLES = {
    "قائد":        "👑",
    "نائب القائد": "🥈",
    "جنرال":       "⭐",
    "عضو":         "🎖️",
}

def _get_roles(alliance: dict) -> dict:
    try:
        return json.loads(alliance.get("roles") or "{}")
    except Exception:
        return {}

def _role_icon(role: str) -> str:
    return ROLES.get(role, "🎖️")

def _treasury(alliance: dict) -> float:
    return float(alliance.get("treasury") or 0)

def _member_role(roles: dict, user_id: int, leader_id: int) -> str:
    if user_id == leader_id:
        return "قائد"
    return roles.get(str(user_id), "عضو")

def _can_manage(user_id: int, alliance: dict, roles: dict) -> bool:
    if user_id == alliance["leader_id"] or is_admin(user_id):
        return True
    role = roles.get(str(user_id), "عضو")
    return role in ("نائب القائد", "جنرال")

async def _notify_all_members(context, alliance: dict, msg: str, exclude: int = None):
    members = json.loads(alliance["members"])
    all_ids = set(members) | {alliance["leader_id"]}
    for uid in all_ids:
        if uid == exclude:
            continue
        try:
            await context.bot.send_message(uid, msg, parse_mode="Markdown")
        except Exception:
            pass

async def _update_alliance_field(alliance_name: str, **kwargs):
    if not kwargs:
        return
    sets = ", ".join(f"{k}=?" for k in kwargs)
    vals = list(kwargs.values()) + [alliance_name]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE alliances SET {sets} WHERE name=?", vals)
        await db.commit()

# ======================== إنشاء حلف ========================
async def create_alliance_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("❌ *ليس لديك دولة.* ابدأ بـ `/start`", parse_mode="Markdown")
        return

    args = context.args
    if not args:
        if not context.user_data.get("awaiting_alliance_name"):
            await update.message.reply_text(
                "━━━━━━━━━━━━━━━━━━━━━\n"
                "🤝 *إنشاء حلف جديد*\n"
                "━━━━━━━━━━━━━━━━━━━━━\n"
                "💡 *الاستخدام:* `انشاء حلف [اسم الحلف]`\n"
                "📌 *مثال:* `انشاء حلف الشرق الأوسط`",
                parse_mode="Markdown"
            )
        else:
            # استُدعي من awaiting_alliance_name
            context.user_data["awaiting_alliance_name"] = False
            name = update.message.text.strip()
            await _do_create_alliance(update, context, user, name)
        return

    alliance_name = " ".join(args)
    await _do_create_alliance(update, context, user, alliance_name)

async def _do_create_alliance(update, context, user, alliance_name: str):
    existing = await get_alliance_by_name(alliance_name)
    if existing:
        await update.message.reply_text(f"❌ *حلف `{alliance_name}` موجود بالفعل.*", parse_mode="Markdown")
        return

    my_alliance = await get_alliance_by_member(user["user_id"])
    if my_alliance:
        await update.message.reply_text(
            f"⚠️ *أنت بالفعل في حلف:* `{my_alliance['name']}`\n"
            f"💡 غادر الحلف أولاً: `مغادره حلف {my_alliance['name']}`",
            parse_mode="Markdown"
        )
        return

    await create_alliance(alliance_name, user["user_id"])
    await _update_alliance_field(alliance_name, roles=json.dumps({}), treasury=0)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🎉 *تم إنشاء حلف `{alliance_name}` بنجاح!*\n"
        f"👑 *أنت القائد الأعلى.*\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"📌 *الأوامر المتاحة:*\n"
        f"• `دعوه {alliance_name} [دولة]` — دعوة عضو\n"
        f"• `حلفي` — عرض معلومات الحلف\n"
        f"• `إيداع في الحلف [مبلغ]` — إيداع ذهب\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

# ======================== دعوة عضو ========================
async def invite_alliance_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("❌ *ليس لديك دولة.*", parse_mode="Markdown")
        return

    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "💡 *الاستخدام:* `دعوه [حلف] [دولة]`\n"
            "📌 *مثال:* `دعوه المحور فرنسا`",
            parse_mode="Markdown"
        )
        return

    alliance_name, target_country = args[0], args[1]
    alliance = await get_alliance_by_name(alliance_name)
    if not alliance:
        await update.message.reply_text(f"❌ *حلف `{alliance_name}` غير موجود.*", parse_mode="Markdown")
        return

    roles = _get_roles(alliance)
    if not _can_manage(user["user_id"], alliance, roles):
        await update.message.reply_text("🚫 *فقط القائد أو نوابه يمكنهم الدعوة.*", parse_mode="Markdown")
        return

    target_user = await get_user_by_country(target_country)
    if not target_user:
        await update.message.reply_text(f"❌ *الدولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    target_alliance = await get_alliance_by_member(target_user["user_id"])
    if target_alliance:
        await update.message.reply_text(
            f"⚠️ *`{target_country}` في حلف `{target_alliance['name']}` بالفعل.*",
            parse_mode="Markdown"
        )
        return

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ قبول الدعوة", callback_data=f"accept_invite_{alliance_name}_{target_user['user_id']}"),
            InlineKeyboardButton("❌ رفض", callback_data="decline_invite")
        ]
    ])

    leader = await get_user(alliance["leader_id"])
    leader_name = leader["country"] if leader else "غير معروف"
    members = json.loads(alliance["members"])
    treasury = _treasury(alliance)

    try:
        await context.bot.send_message(
            target_user["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎉 *دعوة رسمية للانضمام لحلف!*\n"
            f"➖➖➖➖➖➖➖➖➖➖\n"
            f"🤝 *الحلف:* `{alliance_name}`\n"
            f"👑 *القائد:* `{leader_name}`\n"
            f"👥 *الأعضاء:* `{len(members)}`\n"
            f"💰 *خزينة الحلف:* `{treasury:,.0f} ¥`\n"
            f"➖➖➖➖➖➖➖➖➖➖\n"
            f"📩 *الدعوة من:* `{user['country']}`\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown",
            reply_markup=keyboard
        )
        await update.message.reply_text(f"✅ *تم إرسال الدعوة إلى `{target_country}`.*", parse_mode="Markdown")
    except Exception:
        await update.message.reply_text("❌ *فشل إرسال الدعوة: ربما حظر البوت.*", parse_mode="Markdown")

# ======================== قبول الدعوة (كول باك) ========================
async def accept_invite_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    # accept_invite_[alliance_name]_[user_id]
    parts = data.split("_", 3)
    if len(parts) < 4:
        await query.edit_message_text("❌ *خطأ في البيانات.*", parse_mode="Markdown")
        return
    alliance_name = parts[2]
    user_id = int(parts[3])

    user = await get_user(user_id)
    if not user:
        await query.edit_message_text("❌ *حدث خطأ: المستخدم غير موجود.*", parse_mode="Markdown")
        return

    already = await get_alliance_by_member(user_id)
    if already:
        await query.edit_message_text(
            f"⚠️ *أنت بالفعل في حلف `{already['name']}`.*",
            parse_mode="Markdown"
        )
        return

    success = await add_member_to_alliance(alliance_name, user_id)
    if success:
        await query.edit_message_text(
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ *انضممت بنجاح إلى حلف `{alliance_name}`!*\n"
            f"👥 *رتبتك:* 🎖️ عضو\n"
            f"💡 *استخدم `حلفي` لعرض تفاصيل الحلف.*\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
        # إشعار جميع أعضاء الحلف
        alliance = await get_alliance_by_name(alliance_name)
        if alliance:
            await _notify_all_members(
                context, alliance,
                f"🎉 *`{user['country']}` انضم إلى حلف `{alliance_name}`!*\n"
                f"👥 *إجمالي الأعضاء الآن:* `{len(json.loads(alliance['members']))}`",
                exclude=user_id
            )
    else:
        await query.edit_message_text(f"❌ *فشل الانضمام إلى `{alliance_name}`.*", parse_mode="Markdown")

# ======================== عرض معلومات حلفي ========================
async def my_alliance_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("❌ *ليس لديك دولة.*", parse_mode="Markdown")
        return

    alliance = await get_alliance_by_member(user["user_id"])
    if not alliance:
        await update.message.reply_text(
            "⚠️ *أنت لست في أي حلف حالياً.*\n"
            "💡 `انشاء حلف [اسم]` — لإنشاء حلف جديد\n"
            "💡 `دعوه [حلف] [دولتك]` — للانضمام بدعوة",
            parse_mode="Markdown"
        )
        return

    members = json.loads(alliance["members"])
    roles = _get_roles(alliance)
    leader = await get_user(alliance["leader_id"])
    leader_name = leader["country"] if leader else "غير معروف"

    # جمع إحصائيات عسكرية واقتصادية
    total_soldiers = 0
    total_tanks = 0
    total_artillery = 0
    total_gold = 0
    members_text = []

    all_ids = sorted(set(members) | {alliance["leader_id"]})
    for uid in all_ids:
        u = await get_user(uid)
        if u:
            role = _member_role(roles, uid, alliance["leader_id"])
            icon = _role_icon(role)
            total_soldiers += u.get("soldiers", 0)
            total_tanks    += u.get("tanks", 0)
            total_artillery += u.get("artillery", 0)
            total_gold     += u.get("gold", 0)
            members_text.append(
                f"  {icon} `{u['country']}` — {role}\n"
                f"    ⚔️ `{u.get('soldiers',0):,}` جندي | 💰 `{u.get('gold',0):,.0f}¥`"
            )

    treasury = _treasury(alliance)
    created = time.strftime('%Y-%m-%d', time.localtime(alliance.get("created_at", 0)))

    my_role = _member_role(roles, user["user_id"], alliance["leader_id"])

    text = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🤝 *حلف — `{alliance['name']}`*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"👑 *القائد:* `{leader_name}`\n"
        f"🎖️ *رتبتك:* {_role_icon(my_role)} `{my_role}`\n"
        f"📅 *تاريخ الإنشاء:* `{created}`\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"💰 *خزينة الحلف:* `{treasury:,.0f} ¥`\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"⚔️ *القوة العسكرية الإجمالية:*\n"
        f"  👥 الجنود: `{total_soldiers:,}`\n"
        f"  🛡️ الدبابات: `{total_tanks:,}`\n"
        f"  💣 المدفعية: `{total_artillery:,}`\n"
        f"  💰 الذهب الكلي: `{total_gold:,.0f} ¥`\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"👥 *الأعضاء ({len(all_ids)}):*\n"
        + "\n".join(members_text) + "\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 *الأوامر:*\n"
        f"• `دعوه {alliance['name']} [دولة]`\n"
        f"• `إيداع في الحلف [مبلغ]`\n"
        f"• `سحب من الحلف [مبلغ]` (القائد/نائب)\n"
        f"• `إعلان حلف [رسالة]`\n"
        f"• `هجوم جماعي {alliance['name']} علي [دولة]`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")

# ======================== إيداع في خزينة الحلف ========================
async def deposit_treasury_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `إيداع في الحلف [مبلغ]`", parse_mode="Markdown")
        return

    try:
        amount = float(args[0].replace(",", ""))
    except ValueError:
        await update.message.reply_text("❌ *مبلغ غير صحيح.*", parse_mode="Markdown")
        return

    if amount <= 0:
        await update.message.reply_text("❌ *المبلغ يجب أن يكون أكبر من صفر.*", parse_mode="Markdown")
        return

    alliance = await get_alliance_by_member(user["user_id"])
    if not alliance:
        await update.message.reply_text("⚠️ *أنت لست في أي حلف.*", parse_mode="Markdown")
        return

    if user["gold"] < amount:
        await update.message.reply_text(
            f"❌ *رصيدك غير كافٍ!*\n💰 *رصيدك:* `{user['gold']:,.0f} ¥`",
            parse_mode="Markdown"
        )
        return

    await deduct_gold(user["user_id"], amount)
    new_treasury = _treasury(alliance) + amount
    await _update_alliance_field(alliance["name"], treasury=new_treasury)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ *تم الإيداع في خزينة حلف `{alliance['name']}`!*\n"
        f"💰 *المودَع:* `+{amount:,.0f} ¥`\n"
        f"🏦 *خزينة الحلف:* `{new_treasury:,.0f} ¥`\n"
        f"💵 *رصيدك الآن:* `{user['gold']-amount:,.0f} ¥`\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

    # إشعار القائد
    leader = await get_user(alliance["leader_id"])
    if leader and leader["user_id"] != user["user_id"]:
        try:
            await context.bot.send_message(
                leader["user_id"],
                f"💰 *`{user['country']}` أودع `{amount:,.0f} ¥` في خزينة الحلف!*\n"
                f"🏦 *الرصيد الجديد:* `{new_treasury:,.0f} ¥`",
                parse_mode="Markdown"
            )
        except Exception:
            pass

# ======================== سحب من خزينة الحلف ========================
async def withdraw_treasury_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `سحب من الحلف [مبلغ]`", parse_mode="Markdown")
        return

    try:
        amount = float(args[0].replace(",", ""))
    except ValueError:
        await update.message.reply_text("❌ *مبلغ غير صحيح.*", parse_mode="Markdown")
        return

    if amount <= 0:
        await update.message.reply_text("❌ *المبلغ يجب أن يكون أكبر من صفر.*", parse_mode="Markdown")
        return

    alliance = await get_alliance_by_member(user["user_id"])
    if not alliance:
        await update.message.reply_text("⚠️ *أنت لست في أي حلف.*", parse_mode="Markdown")
        return

    roles = _get_roles(alliance)
    my_role = _member_role(roles, user["user_id"], alliance["leader_id"])
    if my_role not in ("قائد", "نائب القائد"):
        await update.message.reply_text(
            "🚫 *فقط القائد ونائب القائد يمكنهما السحب من الخزينة.*",
            parse_mode="Markdown"
        )
        return

    treasury = _treasury(alliance)
    if treasury < amount:
        await update.message.reply_text(
            f"❌ *الخزينة غير كافية!*\n🏦 *رصيد الخزينة:* `{treasury:,.0f} ¥`",
            parse_mode="Markdown"
        )
        return

    new_treasury = treasury - amount
    await _update_alliance_field(alliance["name"], treasury=new_treasury)
    await add_gold(user["user_id"], amount)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ *تم السحب من خزينة حلف `{alliance['name']}`!*\n"
        f"💰 *المسحوب:* `{amount:,.0f} ¥`\n"
        f"🏦 *خزينة الحلف:* `{new_treasury:,.0f} ¥`\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

    # إشعار الأعضاء
    await _notify_all_members(
        context, alliance,
        f"⚠️ *`{user['country']}` سحب `{amount:,.0f} ¥` من خزينة الحلف!*\n"
        f"🏦 *رصيد الخزينة:* `{new_treasury:,.0f} ¥`",
        exclude=user["user_id"]
    )

# ======================== إعلان للحلف ========================
async def broadcast_alliance_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `إعلان حلف [رسالة]`", parse_mode="Markdown")
        return

    alliance = await get_alliance_by_member(user["user_id"])
    if not alliance:
        await update.message.reply_text("⚠️ *أنت لست في أي حلف.*", parse_mode="Markdown")
        return

    roles = _get_roles(alliance)
    if not _can_manage(user["user_id"], alliance, roles):
        await update.message.reply_text("🚫 *فقط القائد أو نوابه يمكنهم الإعلان.*", parse_mode="Markdown")
        return

    message_text = " ".join(args)
    broadcast_msg = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📣 *إعلان رسمي من حلف `{alliance['name']}`*\n"
        f"👤 *بقلم:* `{user['country']}`\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"{message_text}\n"
        f"━━━━━━━━━━━━━━━━━━━━━"
    )

    sent = 0
    members = json.loads(alliance["members"])
    all_ids = set(members) | {alliance["leader_id"]}
    for uid in all_ids:
        if uid == user["user_id"]:
            continue
        try:
            await context.bot.send_message(uid, broadcast_msg, parse_mode="Markdown")
            sent += 1
        except Exception:
            pass

    await update.message.reply_text(
        f"✅ *تم إرسال الإعلان إلى {sent} عضو.*",
        parse_mode="Markdown"
    )

# ======================== منح رتبة ========================
async def set_role_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if len(args) < 2:
        roles_list = " / ".join(ROLES.keys())
        await update.message.reply_text(
            f"💡 *استخدم:* `منح رتبة [دولة] [رتبة]`\n"
            f"📌 *الرتب:* {roles_list}",
            parse_mode="Markdown"
        )
        return

    target_country = args[0]
    role_name = args[1]

    if role_name not in ROLES:
        await update.message.reply_text(
            f"❌ *رتبة غير معروفة.* الرتب المتاحة: {' / '.join(ROLES.keys())}",
            parse_mode="Markdown"
        )
        return

    alliance = await get_alliance_by_member(user["user_id"])
    if not alliance:
        await update.message.reply_text("⚠️ *أنت لست في أي حلف.*", parse_mode="Markdown")
        return

    if alliance["leader_id"] != user["user_id"] and not is_admin(user["user_id"]):
        await update.message.reply_text("🚫 *فقط القائد يمكنه منح الرتب.*", parse_mode="Markdown")
        return

    target = await get_user_by_country(target_country)
    if not target:
        await update.message.reply_text(f"❌ *الدولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    members = json.loads(alliance["members"])
    if target["user_id"] not in members and target["user_id"] != alliance["leader_id"]:
        await update.message.reply_text(f"⚠️ *`{target_country}` ليس عضواً في الحلف.*", parse_mode="Markdown")
        return

    roles = _get_roles(alliance)
    roles[str(target["user_id"])] = role_name
    await _update_alliance_field(alliance["name"], roles=json.dumps(roles))

    await update.message.reply_text(
        f"✅ *تم منح `{target_country}` رتبة {_role_icon(role_name)} `{role_name}`.*",
        parse_mode="Markdown"
    )
    try:
        await context.bot.send_message(
            target["user_id"],
            f"🎖️ *تم ترقيتك إلى رتبة {_role_icon(role_name)} `{role_name}` في حلف `{alliance['name']}`!*\n"
            f"👑 *بواسطة:* `{user['country']}`",
            parse_mode="Markdown"
        )
    except Exception:
        pass

# ======================== مغادرة الحلف ========================
async def leave_alliance_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `مغادره حلف [اسم الحلف]`", parse_mode="Markdown")
        return

    alliance_name = " ".join(args)
    alliance = await get_alliance_by_name(alliance_name)
    if not alliance:
        await update.message.reply_text(f"❌ *حلف `{alliance_name}` غير موجود.*", parse_mode="Markdown")
        return

    members = json.loads(alliance["members"])
    if user["user_id"] not in members and alliance["leader_id"] != user["user_id"]:
        await update.message.reply_text(f"⚠️ *أنت لست عضواً في حلف `{alliance_name}`.*", parse_mode="Markdown")
        return

    if alliance["leader_id"] == user["user_id"]:
        await update.message.reply_text(
            f"⚠️ *أنت قائد الحلف!*\n"
            f"💡 استخدم `حل حلف {alliance_name}` لحل الحلف، أو انقل القيادة.",
            parse_mode="Markdown"
        )
        return

    await remove_member_from_alliance(alliance_name, user["user_id"])
    await update.message.reply_text(f"✅ *غادرت حلف `{alliance_name}`.*", parse_mode="Markdown")

    await _notify_all_members(
        context, alliance,
        f"⚠️ *`{user['country']}` غادر حلف `{alliance_name}`.*",
        exclude=user["user_id"]
    )

# ======================== طرد عضو ========================
async def kick_alliance_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if len(args) < 2:
        await update.message.reply_text("💡 *استخدم:* `اطرد [دولة] من [حلف]`", parse_mode="Markdown")
        return

    target_country = args[0]
    alliance_name = args[2] if (len(args) > 2 and args[1] == "من") else " ".join(args[1:])

    alliance = await get_alliance_by_name(alliance_name)
    if not alliance:
        await update.message.reply_text(f"❌ *حلف `{alliance_name}` غير موجود.*", parse_mode="Markdown")
        return

    roles = _get_roles(alliance)
    if not _can_manage(user["user_id"], alliance, roles):
        await update.message.reply_text("🚫 *فقط القائد أو نوابه يمكنهم الطرد.*", parse_mode="Markdown")
        return

    target_user = await get_user_by_country(target_country)
    if not target_user:
        await update.message.reply_text(f"❌ *الدولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    if target_user["user_id"] == alliance["leader_id"]:
        await update.message.reply_text("🚫 *لا يمكن طرد القائد.*", parse_mode="Markdown")
        return

    members = json.loads(alliance["members"])
    if target_user["user_id"] not in members:
        await update.message.reply_text(f"⚠️ *`{target_country}` ليس عضواً في الحلف.*", parse_mode="Markdown")
        return

    await remove_member_from_alliance(alliance_name, target_user["user_id"])

    await update.message.reply_text(
        f"✅ *تم طرد `{target_country}` من حلف `{alliance_name}`.*",
        parse_mode="Markdown"
    )

    try:
        await context.bot.send_message(
            target_user["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"⚠️ *لقد طُردت من حلف `{alliance_name}`!*\n"
            f"👤 *بواسطة:* `{user['country']}`\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
    except Exception:
        pass

    await _notify_all_members(
        context, alliance,
        f"⚠️ *تم طرد `{target_country}` من الحلف بواسطة `{user['country']}`.*",
        exclude=target_user["user_id"]
    )

# ======================== حل الحلف ========================
async def dissolve_alliance_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `حل حلف [اسم الحلف]`", parse_mode="Markdown")
        return

    alliance_name = " ".join(args)
    alliance = await get_alliance_by_name(alliance_name)
    if not alliance:
        await update.message.reply_text(f"❌ *حلف `{alliance_name}` غير موجود.*", parse_mode="Markdown")
        return

    if alliance["leader_id"] != user["user_id"] and not is_admin(user["user_id"]):
        await update.message.reply_text("🚫 *فقط القائد أو الأدمن يمكنه حل الحلف.*", parse_mode="Markdown")
        return

    # إعادة خزينة الحلف للقائد
    treasury = _treasury(alliance)
    if treasury > 0:
        await add_gold(alliance["leader_id"], treasury)

    # إشعار الجميع قبل الحل
    await _notify_all_members(
        context, alliance,
        f"🔥 *تم حل حلف `{alliance_name}` بواسطة القائد `{user['country']}`!*\n"
        f"💰 *الخزينة (`{treasury:,.0f} ¥`) أُعيدت للقائد.*",
        exclude=user["user_id"]
    )

    await delete_alliance(alliance_name)
    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🗑️ *تم حل حلف `{alliance_name}` نهائياً.*\n"
        f"💰 *تم إرجاع خزينة الحلف:* `{treasury:,.0f} ¥`\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

# ======================== هجوم جماعي ========================
async def alliance_attack_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if len(args) < 3:
        await update.message.reply_text(
            "💡 *الاستخدام:* `هجوم جماعي [حلف] علي [دولة]`\n"
            "📌 *مثال:* `هجوم جماعي المحور علي فرنسا`",
            parse_mode="Markdown"
        )
        return

    alliance_name = args[0]
    target_country = args[2] if args[1] == "علي" else " ".join(args[1:])

    alliance = await get_alliance_by_name(alliance_name)
    if not alliance:
        await update.message.reply_text(f"❌ *حلف `{alliance_name}` غير موجود.*", parse_mode="Markdown")
        return

    roles = _get_roles(alliance)
    if not _can_manage(user["user_id"], alliance, roles):
        await update.message.reply_text("🚫 *فقط القائد أو الجنرالات يمكنهم شن هجوم جماعي.*", parse_mode="Markdown")
        return

    target = await get_user_by_country(target_country)
    if not target:
        await update.message.reply_text(f"❌ *الدولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    members = json.loads(alliance["members"])
    all_ids = set(members) | {alliance["leader_id"]}

    # حساب القوة الكلية
    total_power = 0
    for uid in all_ids:
        u = await get_user(uid)
        if u:
            total_power += u.get("soldiers", 0) + u.get("tanks", 0) * 25 + u.get("artillery", 0) * 50

    sent = 0
    battle_msg = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚔️ *أمر الهجوم الجماعي!*\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"🤝 *الحلف:* `{alliance_name}`\n"
        f"🎯 *الهدف:* `{target_country}`\n"
        f"💪 *القوة الكلية للحلف:* `{total_power:,}`\n"
        f"👑 *الأمر من:* `{user['country']}`\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"⚔️ *شن هجومك:* `هجوم علي {target_country}`\n"
        f"━━━━━━━━━━━━━━━━━━━━━"
    )

    for uid in all_ids:
        if uid == user["user_id"]:
            continue
        try:
            await context.bot.send_message(uid, battle_msg, parse_mode="Markdown")
            sent += 1
        except Exception:
            pass

    # إشعار الدولة المستهدفة
    try:
        await context.bot.send_message(
            target["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🚨 *تحذير: هجوم جماعي وشيك!*\n"
            f"🤝 *حلف `{alliance_name}` أعلن الهجوم على `{target_country}`!*\n"
            f"💪 *قوتهم المشتركة:* `{total_power:,}`\n"
            f"🛡️ *جهّز دفاعاتك!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
    except Exception:
        pass

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚔️ *تم إرسال أمر الهجوم إلى {sent} عضو.*\n"
        f"🎯 *الهدف:* `{target_country}`\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

# ======================== جيش الحلف ========================
async def alliance_army_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `جيش الحلف [اسم]`", parse_mode="Markdown")
        return

    alliance_name = " ".join(args)
    alliance = await get_alliance_by_name(alliance_name)
    if not alliance:
        await update.message.reply_text(f"❌ *حلف `{alliance_name}` غير موجود.*", parse_mode="Markdown")
        return

    members = json.loads(alliance["members"])
    all_ids = sorted(set(members) | {alliance["leader_id"]})

    total = {"soldiers": 0, "tanks": 0, "artillery": 0, "warplanes": 0, "navy": 0, "gold": 0}
    member_lines = []
    roles = _get_roles(alliance)

    for uid in all_ids:
        u = await get_user(uid)
        if u:
            role = _member_role(roles, uid, alliance["leader_id"])
            icon = _role_icon(role)
            s = u.get("soldiers", 0)
            t = u.get("tanks", 0)
            a = u.get("artillery", 0)
            w = u.get("warplanes", 0)
            n = u.get("navy", 0)
            g = u.get("gold", 0)
            total["soldiers"] += s
            total["tanks"] += t
            total["artillery"] += a
            total["warplanes"] += w
            total["navy"] += n
            total["gold"] += g
            member_lines.append(
                f"  {icon} `{u['country']}`\n"
                f"    👥`{s:,}` ⚔️`{t:,}`🛡 💣`{a:,}` ✈️`{w:,}` ⚓`{n:,}`"
            )

    power = total["soldiers"] + total["tanks"]*25 + total["artillery"]*50 + total["warplanes"]*80 + total["navy"]*60

    text = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚔️ *جيش حلف `{alliance_name}`*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 *جنود:* `{total['soldiers']:,}`\n"
        f"🛡️ *دبابات:* `{total['tanks']:,}`\n"
        f"💣 *مدفعية:* `{total['artillery']:,}`\n"
        f"✈️ *طائرات:* `{total['warplanes']:,}`\n"
        f"⚓ *سفن:* `{total['navy']:,}`\n"
        f"💥 *القوة الكلية:* `{power:,}`\n"
        f"💰 *الذهب الكلي:* `{total['gold']:,.0f} ¥`\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"*الأعضاء:*\n" + "\n".join(member_lines) + "\n"
        f"━━━━━━━━━━━━━━━━━━━━━"
    )
    await update.message.reply_text(text, parse_mode="Markdown")

# ======================== قائمة الأحلاف ========================
async def list_alliances_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT name, leader_id, members, treasury, created_at FROM alliances ORDER BY created_at DESC") as cur:
            rows = await cur.fetchall()

    if not rows:
        await update.message.reply_text("📭 *لا توجد أحلاف مسجلة حالياً.*", parse_mode="Markdown")
        return

    text = "━━━━━━━━━━━━━━━━━━━━━\n🏛️ *قائمة الأحلاف في عصر الأمم*\n━━━━━━━━━━━━━━━━━━━━━\n"
    for row in rows:
        leader = await get_user(row["leader_id"])
        leader_name = leader["country"] if leader else "غير معروف"
        members = json.loads(row["members"])
        treasury = float(row["treasury"] or 0)
        text += (
            f"🤝 *{row['name']}*\n"
            f"  👑 القائد: `{leader_name}`\n"
            f"  👥 الأعضاء: `{len(members)}`\n"
            f"  💰 الخزينة: `{treasury:,.0f} ¥`\n"
            f"  ➖➖➖➖➖➖➖\n"
        )
    await update.message.reply_text(text, parse_mode="Markdown")

# ======================== معالج الكول باك ========================
async def alliances_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data

    if data.startswith("accept_invite_"):
        await accept_invite_callback(update, context)
    elif data == "decline_invite":
        await query.answer("❌ تم رفض الدعوة.")
        await query.edit_message_text("❌ *لقد رفضت الدعوة.*", parse_mode="Markdown")
