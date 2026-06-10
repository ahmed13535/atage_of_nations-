import json
import time
import aiosqlite
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
from database import (
    get_user, get_user_by_country, get_alliance, create_alliance,
    join_alliance, update_user, deduct_gold, add_gold, get_cooldown, set_cooldown
)
from config import COUNTRIES, DB_PATH

# ======================== العلاقات الدبلوماسية ========================
RELATION_TYPES = {
    "peace":          ("🕊️", "معاهدة سلام",           24 * 3600),     # 24 ساعة
    "non_aggression": ("🔒", "عدم اعتداء",             7 * 24 * 3600), # 7 أيام
    "trade":          ("📈", "اتفاقية تجارية",          7 * 24 * 3600), # 7 أيام
}

TRANSFER_FEE_PCT = 0.05  # 5% عمولة تحويل

async def _get_relations(user_id: int) -> list[dict]:
    now = int(time.time())
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM diplomatic_relations WHERE (user_id=? OR target_id=?) AND expires_at>? AND status='active'",
            (user_id, user_id, now)
        ) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

async def _get_relation(user_id: int, target_id: int, relation_type: str) -> dict | None:
    now = int(time.time())
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT * FROM diplomatic_relations 
               WHERE ((user_id=? AND target_id=?) OR (user_id=? AND target_id=?))
               AND relation_type=? AND expires_at>? AND status='active'""",
            (user_id, target_id, target_id, user_id, relation_type, now)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

async def _create_relation(user_id: int, target_id: int, relation_type: str, duration: int):
    expires_at = int(time.time()) + duration
    async with aiosqlite.connect(DB_PATH) as db:
        # إلغاء أي اتفاقية سابقة من نفس النوع
        await db.execute(
            """UPDATE diplomatic_relations SET status='cancelled'
               WHERE ((user_id=? AND target_id=?) OR (user_id=? AND target_id=?))
               AND relation_type=?""",
            (user_id, target_id, target_id, user_id, relation_type)
        )
        await db.execute(
            """INSERT INTO diplomatic_relations (user_id, target_id, relation_type, created_at, expires_at, status)
               VALUES (?, ?, ?, ?, ?, 'active')""",
            (user_id, target_id, relation_type, int(time.time()), expires_at)
        )
        await db.commit()

def _fmt_time(secs: int) -> str:
    d = secs // 86400
    h = (secs % 86400) // 3600
    m = (secs % 3600) // 60
    parts = []
    if d: parts.append(f"{d} يوم")
    if h: parts.append(f"{h} ساعة")
    if m: parts.append(f"{m} دقيقة")
    return " و".join(parts) or "أقل من دقيقة"

# ======================== قائمة الدبلوماسية ========================
async def diplomacy_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("❌ ليس لديك دولة. ابدأ بـ /start")
        return

    alliance = await get_alliance(user["user_id"])
    if alliance:
        members = json.loads(alliance["members"])
        alliance_text = (
            f"🤝 *{alliance['name']}* | 👥 `{len(members)}` عضو"
        )
    else:
        alliance_text = "⚠️ لست في أي حلف"

    # العلاقات النشطة
    relations = await _get_relations(user["user_id"])
    rel_count = len(relations)

    text = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🌐 *الدبلوماسية — `{user['country']}`*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🤝 *الحلف:* {alliance_text}\n"
        f"📊 *اتفاقياتك النشطة:* `{rel_count}`\n"
        f"━━━━━━━━━━━━━━━━━━━━━"
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🤝 إنشاء / معلومات حلف", callback_data="create_alliance"),
         InlineKeyboardButton("👥 أعضاء حلفي", callback_data="alliance_members")],
        [InlineKeyboardButton("🕊️ معاهدة سلام", callback_data="peace_menu"),
         InlineKeyboardButton("🔒 عدم اعتداء", callback_data="non_aggression_menu")],
        [InlineKeyboardButton("📈 اتفاقية تجارية", callback_data="trade_menu"),
         InlineKeyboardButton("📊 علاقاتي الدبلوماسية", callback_data="diplomatic_status")],
        [InlineKeyboardButton("💸 تحويل ذهب", callback_data="transfer_menu"),
         InlineKeyboardButton("🔙 رجوع", callback_data="diplomacy_back")],
    ])
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)

# ======================== معالج الكول باك ========================
async def diplomacy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = await get_user(query.from_user.id)
    if not user:
        return

    data = query.data

    if data == "create_alliance":
        context.user_data["awaiting_alliance_name"] = True
        await query.edit_message_text(
            "🤝 *إنشاء حلف جديد*\n———————————————\nاكتب اسم الحلف:",
            parse_mode="Markdown"
        )
        return

    if data == "alliance_members":
        alliance = await get_alliance(user["user_id"])
        if not alliance:
            await query.answer("⚠️ لست في أي حلف!", show_alert=True)
            return
        members = json.loads(alliance["members"])
        text = f"━━━━━━━━━━━━━━━━━━━━━\n🤝 *حلف {alliance['name']}*\n━━━━━━━━━━━━━━━━━━━━━\n"
        for m_id in set(members) | {alliance["leader_id"]}:
            m_user = await get_user(m_id)
            if m_user:
                icon = "👑" if m_id == alliance["leader_id"] else "🎖️"
                text += f"  {icon} `{m_user['country']}`\n"
        await query.edit_message_text(text, parse_mode="Markdown")
        return

    if data in ("peace_menu", "non_aggression_menu", "trade_menu"):
        rel_type = {"peace_menu": "peace", "non_aggression_menu": "non_aggression", "trade_menu": "trade"}[data]
        icon, label, _ = RELATION_TYPES[rel_type]
        buttons = []
        for country in COUNTRIES:
            if country == user["country"]:
                continue
            existing = await _get_relation_quick(user["user_id"], country, rel_type)
            status = " ✅" if existing else ""
            buttons.append([InlineKeyboardButton(
                f"{COUNTRIES[country].get('emoji', '🏳️')} {country}{status}",
                callback_data=f"req_{rel_type}_{country}"
            )])
        buttons.append([InlineKeyboardButton("🔙 رجوع", callback_data="diplomacy_back")])
        await query.edit_message_text(
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"{icon} *{label}*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"اختر الدولة التي تريد الاتفاقية معها:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(buttons[:20])
        )
        return

    if data.startswith("req_"):
        parts = data.split("_", 2)  # req_[type]_[country]
        if len(parts) < 3:
            return
        rel_type = parts[1]
        target_country = parts[2]

        if rel_type not in RELATION_TYPES:
            return

        icon, label, duration = RELATION_TYPES[rel_type]
        target = await get_user_by_country(target_country)
        if not target:
            await query.answer("⚠️ لا يوجد حاكم لهذه الدولة", show_alert=True)
            return

        # إرسال طلب مع أزرار قبول/رفض
        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ قبول", callback_data=f"accept_{rel_type}_{user['user_id']}"),
                InlineKeyboardButton("❌ رفض", callback_data=f"decline_{rel_type}_{user['user_id']}")
            ]
        ])
        try:
            await context.bot.send_message(
                target["user_id"],
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"{icon} *طلب {label}*\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🌍 *من:* `{user['country']}`\n"
                f"⏳ *مدة الاتفاقية:* `{_fmt_time(duration)}`\n"
                f"━━━━━━━━━━━━━━━━━━━━━",
                parse_mode="Markdown",
                reply_markup=keyboard
            )
            await query.edit_message_text(
                f"✅ *تم إرسال طلب {label} إلى `{target_country}`.*",
                parse_mode="Markdown"
            )
        except Exception:
            await query.edit_message_text("❌ *فشل إرسال الطلب: المستخدم ربما حظر البوت.*", parse_mode="Markdown")
        return

    if data.startswith("accept_"):
        parts = data.split("_", 2)
        if len(parts) < 3:
            return
        rel_type = parts[1]
        requester_id = int(parts[2])

        if rel_type not in RELATION_TYPES:
            return

        icon, label, duration = RELATION_TYPES[rel_type]
        requester = await get_user(requester_id)
        if not requester:
            await query.edit_message_text("❌ *حدث خطأ: المستخدم غير موجود.*", parse_mode="Markdown")
            return

        await _create_relation(requester_id, user["user_id"], rel_type, duration)

        await query.edit_message_text(
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ *تم قبول {label} مع `{requester['country']}`!*\n"
            f"⏳ *المدة:* `{_fmt_time(duration)}`\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
        try:
            await context.bot.send_message(
                requester_id,
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"✅ *`{user['country']}` قبلت {label}!*\n"
                f"⏳ *المدة:* `{_fmt_time(duration)}`\n"
                f"━━━━━━━━━━━━━━━━━━━━━",
                parse_mode="Markdown"
            )
        except Exception:
            pass
        return

    if data.startswith("decline_"):
        parts = data.split("_", 2)
        if len(parts) < 3:
            return
        rel_type = parts[1]
        requester_id = int(parts[2])
        requester = await get_user(requester_id)
        icon, label, _ = RELATION_TYPES.get(rel_type, ("❌", "الطلب", 0))

        await query.edit_message_text(f"❌ *لقد رفضت {label}.*", parse_mode="Markdown")
        if requester:
            try:
                await context.bot.send_message(
                    requester_id,
                    f"❌ *`{user['country']}` رفضت {label}.*",
                    parse_mode="Markdown"
                )
            except Exception:
                pass
        return

    if data == "diplomatic_status":
        await _show_diplomatic_status(query, user)
        return

    if data == "transfer_menu":
        await query.edit_message_text(
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💸 *تحويل الذهب*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 *الاستخدام:*\n"
            f"`تحويل [مبلغ] [دولة]`\n"
            f"📌 *مثال:* `تحويل 500000 فرنسا`\n"
            f"⚠️ *رسوم التحويل:* `5%`\n"
            f"💰 *رصيدك:* `{user['gold']:,.0f} ¥`\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
        return

    if data == "diplomacy_back":
        await diplomacy_handler(update, context)
        return

    await query.edit_message_text("⚠️ *هذه الخاصية قيد التطوير.*", parse_mode="Markdown")

async def _get_relation_quick(user_id: int, country: str, rel_type: str) -> bool:
    target = await get_user_by_country(country)
    if not target:
        return False
    rel = await _get_relation(user_id, target["user_id"], rel_type)
    return rel is not None

async def _show_diplomatic_status(query, user: dict):
    relations = await _get_relations(user["user_id"])
    now = int(time.time())

    if not relations:
        text = (
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 *علاقاتك الدبلوماسية*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📭 *لا توجد اتفاقيات نشطة حالياً.*\n"
            f"━━━━━━━━━━━━━━━━━━━━━"
        )
    else:
        text = (
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 *علاقاتك الدبلوماسية — `{user['country']}`*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
        )
        for rel in relations:
            partner_id = rel["target_id"] if rel["user_id"] == user["user_id"] else rel["user_id"]
            partner = await get_user(partner_id)
            partner_name = partner["country"] if partner else "غير معروف"
            rel_type = rel["relation_type"]
            if rel_type in RELATION_TYPES:
                icon, label, _ = RELATION_TYPES[rel_type]
            else:
                icon, label = "📋", rel_type
            remaining = rel["expires_at"] - now
            text += (
                f"{icon} *{label}* مع `{partner_name}`\n"
                f"  ⏳ يبقى: `{_fmt_time(remaining)}`\n"
                f"  ➖➖➖➖➖➖➖\n"
            )

    await query.edit_message_text(text, parse_mode="Markdown")

# ======================== معاهدة سلام (نصية) ========================
async def peace_treaty_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `معاهدة سلام مع [دولة]`", parse_mode="Markdown")
        return

    target_country = " ".join(args)
    target = await get_user_by_country(target_country)
    if not target:
        await update.message.reply_text(f"❌ *الدولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    if target["user_id"] == user["user_id"]:
        await update.message.reply_text("❌ *لا يمكنك إرسال معاهدة سلام لنفسك.*", parse_mode="Markdown")
        return

    # فحص الاتفاقية الموجودة
    existing = await _get_relation(user["user_id"], target["user_id"], "peace")
    if existing:
        remaining = existing["expires_at"] - int(time.time())
        await update.message.reply_text(
            f"✅ *لديك بالفعل معاهدة سلام مع `{target_country}`.*\n"
            f"⏳ *تبقى:* `{_fmt_time(remaining)}`",
            parse_mode="Markdown"
        )
        return

    icon, label, duration = RELATION_TYPES["peace"]
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ قبول السلام", callback_data=f"accept_peace_{user['user_id']}"),
            InlineKeyboardButton("❌ رفض", callback_data=f"decline_peace_{user['user_id']}")
        ]
    ])

    try:
        await context.bot.send_message(
            target["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🕊️ *طلب معاهدة سلام*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌍 *من:* `{user['country']}`\n"
            f"⏳ *المدة:* `{_fmt_time(duration)}`\n"
            f"🛡️ *لن نهاجم بعضنا لمدة 24 ساعة.*\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown",
            reply_markup=keyboard
        )
        await update.message.reply_text(
            f"✅ *تم إرسال طلب معاهدة السلام إلى `{target_country}`.*",
            parse_mode="Markdown"
        )
    except Exception:
        await update.message.reply_text("❌ *فشل الإرسال: ربما حظر المستخدم البوت.*", parse_mode="Markdown")

# ======================== الحماية ========================
async def protect_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "🛡️ *نظام الحماية*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "💡 استخدم معاهدة عدم الاعتداء للحماية المتبادلة:\n"
        "`دبلوماسية` ← `🔒 عدم اعتداء`\n"
        "━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

async def accept_protection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("💡 استخدم الأزرار في رسالة الطلب للقبول.", parse_mode="Markdown")

async def reject_protection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("💡 استخدم الأزرار في رسالة الطلب للرفض.", parse_mode="Markdown")

async def remove_protection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("💡 الاتفاقيات تنتهي تلقائياً بعد مدتها.", parse_mode="Markdown")

# ======================== فحص العلاقة قبل الهجوم ========================
async def check_peace_pact(attacker_id: int, defender_id: int) -> bool:
    """يرجع True إذا كانت هناك معاهدة سلام أو عدم اعتداء نشطة"""
    for rel_type in ("peace", "non_aggression"):
        rel = await _get_relation(attacker_id, defender_id, rel_type)
        if rel:
            return True
    return False

# ======================== تحويل الذهب (مع رسوم) ========================
async def send_aid_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    # الحصول على المعاملات من args أو من نص الرسالة مباشرة
    args = context.args
    if not args or len(args) < 2:
        # محاولة استخراج من نص الرسالة
        import re
        text = update.message.text or ""
        m = re.match(r"تحويل\s+(\d[\d,]*)\s+(.+)$", text.strip())
        if m:
            amount_str = m.group(1).replace(",", "")
            target_country = m.group(2).strip()
            try:
                amount = float(amount_str)
            except ValueError:
                await update.message.reply_text("❌ *مبلغ غير صحيح.*", parse_mode="Markdown")
                return
        else:
            await update.message.reply_text(
                "━━━━━━━━━━━━━━━━━━━━━\n"
                "💸 *تحويل الذهب*\n"
                "━━━━━━━━━━━━━━━━━━━━━\n"
                "💡 *الاستخدام:* `تحويل [مبلغ] [دولة]`\n"
                "📌 *مثال:* `تحويل 1000000 فرنسا`\n"
                f"⚠️ *رسوم:* `5%`\n"
                f"💰 *رصيدك:* `{user['gold']:,.0f} ¥`\n"
                "━━━━━━━━━━━━━━━━━━━━━",
                parse_mode="Markdown"
            )
            return
    else:
        try:
            amount = float(args[0].replace(",", ""))
        except ValueError:
            await update.message.reply_text("❌ *مبلغ غير صحيح.*", parse_mode="Markdown")
            return
        target_country = " ".join(args[1:])

    if amount <= 0:
        await update.message.reply_text("❌ *المبلغ يجب أن يكون أكبر من صفر.*", parse_mode="Markdown")
        return

    MIN_TRANSFER = 1000
    if amount < MIN_TRANSFER:
        await update.message.reply_text(f"❌ *الحد الأدنى للتحويل:* `{MIN_TRANSFER:,} ¥`", parse_mode="Markdown")
        return

    target = await get_user_by_country(target_country)
    if not target:
        await update.message.reply_text(f"❌ *دولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    if target["user_id"] == user["user_id"]:
        await update.message.reply_text("❌ *لا يمكنك التحويل لنفسك.*", parse_mode="Markdown")
        return

    fee = int(amount * TRANSFER_FEE_PCT)
    total_deducted = amount + fee

    if user["gold"] < total_deducted:
        await update.message.reply_text(
            f"❌ *رصيدك غير كافٍ!*\n"
            f"💰 *المبلغ:* `{amount:,.0f} ¥`\n"
            f"💳 *الرسوم (5%):* `{fee:,.0f} ¥`\n"
            f"📊 *الإجمالي المطلوب:* `{total_deducted:,.0f} ¥`\n"
            f"💵 *رصيدك:* `{user['gold']:,.0f} ¥`",
            parse_mode="Markdown"
        )
        return

    await deduct_gold(user["user_id"], total_deducted)
    await add_gold(target["user_id"], amount)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ *تم التحويل بنجاح!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📤 *المرسَل إليه:* `{target_country}`\n"
        f"💰 *المبلغ المحوَّل:* `{amount:,.0f} ¥`\n"
        f"💳 *رسوم التحويل (5%):* `-{fee:,.0f} ¥`\n"
        f"📊 *إجمالي المخصوم:* `-{total_deducted:,.0f} ¥`\n"
        f"💵 *رصيدك الجديد:* `{user['gold']-total_deducted:,.0f} ¥`\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

    # إشعار المستلم
    try:
        await context.bot.send_message(
            target["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎁 *وصلك تحويل مالي!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📤 *من:* `{user['country']}`\n"
            f"💰 *المبلغ:* `+{amount:,.0f} ¥`\n"
            f"💵 *رصيدك الجديد:* `{target['gold']+amount:,.0f} ¥`\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
    except Exception:
        pass

# ======================== إنشاء حلف (للدبلوماسية) ========================
async def create_alliance_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from handlers.alliances import create_alliance_handler as alliances_create
    await alliances_create(update, context)
