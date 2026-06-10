import time
import random
import aiosqlite
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
from database import (
    get_user, update_user, deduct_gold, add_gold, get_user_by_country,
    get_cooldown, set_cooldown, get_buildings,
    get_nuclear_project, update_nuclear_project,
    get_bio_project, update_bio_project,
    update_occupation, get_all_users
)
from config import COUNTRIES, DB_PATH

# ======================== أدوات مساعدة ========================
def _progress_bar(current: int, total: int, length: int = 12) -> str:
    if total <= 0:
        return "░" * length
    filled = int((current / total) * length)
    return "█" * filled + "░" * (length - filled)

def _pct(current: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return min(100.0, current / total * 100)

def _fmt_time_remaining(cycles: int, interval_seconds: int = 60) -> str:
    secs = cycles * interval_seconds
    h = secs // 3600
    m = (secs % 3600) // 60
    if h > 0:
        return f"{h} ساعة و{m} دقيقة"
    return f"{m} دقيقة"

# ======================== المشروع النووي ========================
async def nuclear_status_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("❌ *ليس لديك دولة.* ابدأ بـ `/start`", parse_mode="Markdown")
        return

    project = await get_nuclear_project(user["user_id"])
    buildings = await get_buildings(user["user_id"])
    has_reactor = "مفاعل_نووي" in buildings and buildings["مفاعل_نووي"]["level"] >= 10

    # القنبلة الذرية
    ATOMIC_MAX = 144
    a_cycles_done = ATOMIC_MAX - project.get("atomic_cycles", 0)
    a_pct = _pct(a_cycles_done, ATOMIC_MAX)
    a_bar = _progress_bar(a_cycles_done, ATOMIC_MAX)
    a_time = _fmt_time_remaining(project.get("atomic_cycles", 0)) if project.get("atomic_cycles", 0) > 0 else "—"
    a_status = "🔬 قيد التخصيب" if project.get("atomic_cycles", 0) > 0 else "⏸️ خامل"

    # القنبلة الهيدروجينية
    HYDROGEN_MAX = 144
    h_cycles_done = HYDROGEN_MAX - project.get("hydrogen_cycles", 0)
    h_pct = _pct(h_cycles_done, HYDROGEN_MAX)
    h_bar = _progress_bar(h_cycles_done, HYDROGEN_MAX)
    h_time = _fmt_time_remaining(project.get("hydrogen_cycles", 0)) if project.get("hydrogen_cycles", 0) > 0 else "—"
    h_status = "🔬 قيد التخصيب" if project.get("hydrogen_cycles", 0) > 0 else "⏸️ خامل"

    cd_atomic = await get_cooldown(user["user_id"], "nuke_atomic")
    cd_hydrogen = await get_cooldown(user["user_id"], "nuke_hydrogen")

    text = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"☢️ *المشروع النووي — {user['country']}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🏗️ *المفاعل النووي:* {'✅ مفعّل (مستوى '+str(buildings['مفاعل_نووي']['level'])+')' if has_reactor else '❌ غير مبنٍ (مستوى 10 مطلوب)'}\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"💣 *القنبلة الذرية*\n"
        f"  📦 جاهزة: `{project.get('atomic_completed', 0)}` قنبلة\n"
        f"  {a_bar} `{a_pct:.0f}%`\n"
        f"  📊 الحالة: {a_status}\n"
        f"  ⏳ الوقت المتبقي: `{a_time}`\n"
        + (f"  🚀 كول داون الضرب: `{cd_atomic//60} دقيقة`\n" if cd_atomic > 0 else "  🚀 الضرب: جاهز\n") +
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"💥 *القنبلة الهيدروجينية*\n"
        f"  📦 جاهزة: `{project.get('hydrogen_completed', 0)}` قنبلة\n"
        f"  {h_bar} `{h_pct:.0f}%`\n"
        f"  📊 الحالة: {h_status}\n"
        f"  ⏳ الوقت المتبقي: `{h_time}`\n"
        + (f"  🚀 كول داون الضرب: `{cd_hydrogen//60} دقيقة`\n" if cd_hydrogen > 0 else "  🚀 الضرب: جاهز\n") +
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💡 *الأوامر:*\n"
        f"• `تخصيب قنبلة_ذرية` — 700M ¥ | 12 ساعة\n"
        f"• `تخصيب قنبلة_هيدروجينية` — 1B ¥ | 12 ساعة\n"
        f"• `إلغاء تخصيب`\n"
        f"• `اضرب قنبلة_ذرية [دولة]`\n"
        f"• `اضرب قنبلة_هيدروجينية [دولة]`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")

async def enrich_atomic_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    buildings = await get_buildings(user["user_id"])
    if "مفاعل_نووي" not in buildings or buildings["مفاعل_نووي"]["level"] < 10:
        await update.message.reply_text(
            "❌ *تحتاج مفاعل نووي مستوى 10+ لبدء التخصيب.*\n"
            "💡 ابنِه من قائمة البنية التحتية.",
            parse_mode="Markdown"
        )
        return

    project = await get_nuclear_project(user["user_id"])
    if project["atomic_cycles"] > 0:
        remaining = _fmt_time_remaining(project["atomic_cycles"])
        bar = _progress_bar(144 - project["atomic_cycles"], 144)
        await update.message.reply_text(
            f"⚠️ *تخصيب ذري جارٍ بالفعل!*\n"
            f"  {bar} `{_pct(144 - project['atomic_cycles'], 144):.0f}%`\n"
            f"  ⏳ متبقي: `{remaining}`",
            parse_mode="Markdown"
        )
        return

    cost = 700_000_000
    if user["gold"] < cost:
        await update.message.reply_text(
            f"❌ *ذهب غير كافٍ!*\n"
            f"💰 *تحتاج:* `{cost:,.0f} ¥`\n"
            f"💵 *رصيدك:* `{user['gold']:,.0f} ¥`",
            parse_mode="Markdown"
        )
        return

    await deduct_gold(user["user_id"], cost)
    await update_nuclear_project(user["user_id"], atomic_cycles=144)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔬 *بدأ تخصيب القنبلة الذرية!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 *التكلفة:* `-{cost:,.0f} ¥`\n"
        f"⏳ *المدة المتوقعة:* `12 ساعة`\n"
        f"📊 *التقدم:* {_progress_bar(0, 144)} `0%`\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💡 استخدم `مشروعي النووي` لمتابعة التقدم.",
        parse_mode="Markdown"
    )

async def enrich_hydrogen_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    buildings = await get_buildings(user["user_id"])
    if "مفاعل_نووي" not in buildings or buildings["مفاعل_نووي"]["level"] < 10:
        await update.message.reply_text(
            "❌ *تحتاج مفاعل نووي مستوى 10+ لتخصيب القنبلة الهيدروجينية.*",
            parse_mode="Markdown"
        )
        return

    project = await get_nuclear_project(user["user_id"])
    if project["atomic_completed"] < 1:
        await update.message.reply_text(
            "❌ *تحتاج قنبلة ذرية جاهزة أولاً لتصنيع الهيدروجينية.*\n"
            "💡 استخدم `تخصيب قنبلة_ذرية` أولاً.",
            parse_mode="Markdown"
        )
        return

    if project["hydrogen_cycles"] > 0:
        remaining = _fmt_time_remaining(project["hydrogen_cycles"])
        await update.message.reply_text(
            f"⚠️ *تخصيب هيدروجيني جارٍ بالفعل!*\n"
            f"⏳ متبقي: `{remaining}`",
            parse_mode="Markdown"
        )
        return

    cost = 1_000_000_000
    if user["gold"] < cost:
        await update.message.reply_text(
            f"❌ *ذهب غير كافٍ!*\n💰 *تحتاج:* `{cost:,.0f} ¥`",
            parse_mode="Markdown"
        )
        return

    await deduct_gold(user["user_id"], cost)
    await update_nuclear_project(user["user_id"], hydrogen_cycles=144)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💥 *بدأ تخصيب القنبلة الهيدروجينية!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 *التكلفة:* `-{cost:,.0f} ¥`\n"
        f"⏳ *المدة:* `12 ساعة`\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

async def cancel_enrich_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    project = await get_nuclear_project(user["user_id"])
    if project["atomic_cycles"] == 0 and project["hydrogen_cycles"] == 0:
        await update.message.reply_text("⚠️ *لا يوجد مشروع تخصيب نشط لإلغائه.*", parse_mode="Markdown")
        return

    which = []
    if project["atomic_cycles"] > 0:
        which.append("الذري")
    if project["hydrogen_cycles"] > 0:
        which.append("الهيدروجيني")

    await update_nuclear_project(user["user_id"], atomic_cycles=0, hydrogen_cycles=0)
    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"❌ *تم إلغاء التخصيب {' و'.join(which)}!*\n"
        f"💸 *المبلغ المدفوع غير قابل للاسترداد.*\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

async def drop_atomic_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `اضرب قنبلة_ذرية [دولة]`", parse_mode="Markdown")
        return

    target_country = " ".join(args)
    target = await get_user_by_country(target_country)
    if not target:
        await update.message.reply_text(f"❌ *دولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    project = await get_nuclear_project(user["user_id"])
    if project["atomic_completed"] == 0:
        await update.message.reply_text(
            "❌ *ليس لديك قنبلة ذرية جاهزة!*\n💡 استخدم `تخصيب قنبلة_ذرية` أولاً.",
            parse_mode="Markdown"
        )
        return

    cd = await get_cooldown(user["user_id"], "nuke_atomic")
    if cd > 0:
        await update.message.reply_text(
            f"⏳ *يجب الانتظار `{cd//60}` دقيقة قبل الضربة القادمة.*",
            parse_mode="Markdown"
        )
        return

    # تدمير 80% من الجيش + تأثير إشعاعي على المعنويات
    destroyed = int(target["soldiers"] * 0.80)
    new_soldiers = target["soldiers"] - destroyed
    new_morale = max(20, target.get("morale", 80) - 25)
    await update_user(target["user_id"], soldiers=new_soldiers, morale=new_morale)

    # استهلاك القنبلة + كول داون
    await update_nuclear_project(user["user_id"], atomic_completed=project["atomic_completed"] - 1)
    await set_cooldown(user["user_id"], "nuke_atomic", 3600)
    # إشعاع يدوم 12 ساعة (كول داون على التجنيد)
    await set_cooldown(target["user_id"], "radiation_debuff", 43200)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"☢️ *ضربة نووية ذرية على {target_country}!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💀 *جيش مدمَّر:* `{destroyed:,}` جندي (`80%`)\n"
        f"👥 *جيش {target_country} الآن:* `{new_soldiers:,}`\n"
        f"📉 *المعنويات:* `{new_morale}%`\n"
        f"☠️ *تأثير إشعاعي لـ 12 ساعة*\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

    # إشعار الهدف
    try:
        await context.bot.send_message(
            target["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"☢️ *تعرضت لضربة نووية ذرية!*\n"
            f"⚔️ *المهاجم:* `{user['country']}`\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💀 *خسرت `{destroyed:,}` جندي (80%)*\n"
            f"📉 *معنوياتك:* `{new_morale}%`\n"
            f"☠️ *تأثير إشعاعي لمدة 12 ساعة*\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
    except Exception:
        pass

    # إشعار دولي لجميع اللاعبين
    await _broadcast_nuke_event(context, user["country"], target_country, "ذرية")

async def drop_hydrogen_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `اضرب قنبلة_هيدروجينية [دولة]`", parse_mode="Markdown")
        return

    target_country = " ".join(args)
    target = await get_user_by_country(target_country)
    if not target:
        await update.message.reply_text(f"❌ *دولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    project = await get_nuclear_project(user["user_id"])
    if project["hydrogen_completed"] == 0:
        await update.message.reply_text(
            "❌ *ليس لديك قنبلة هيدروجينية جاهزة!*",
            parse_mode="Markdown"
        )
        return

    cd = await get_cooldown(user["user_id"], "nuke_hydrogen")
    if cd > 0:
        await update.message.reply_text(
            f"⏳ *يجب الانتظار `{cd//60}` دقيقة.*",
            parse_mode="Markdown"
        )
        return

    # تدمير 99% من الجيش + احتلال فوري + موراله
    destroyed = int(target["soldiers"] * 0.99)
    new_soldiers = max(0, target["soldiers"] - destroyed)
    new_morale = max(10, target.get("morale", 80) - 50)
    await update_user(target["user_id"], soldiers=new_soldiers, morale=new_morale)

    # احتلال فوري لعاصمة الدولة
    color = COUNTRIES.get(user["country"], {}).get("color", (180, 180, 180))
    try:
        await update_occupation(target_country, user["country"], 100, color)
    except Exception:
        pass

    await update_nuclear_project(user["user_id"], hydrogen_completed=project["hydrogen_completed"] - 1)
    await set_cooldown(user["user_id"], "nuke_hydrogen", 7200)
    await set_cooldown(target["user_id"], "radiation_debuff", 86400)  # 24 ساعة

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💥 *ضربة هيدروجينية على {target_country}!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💀 *جيش مدمَّر:* `{destroyed:,}` جندي (`99%`)\n"
        f"🏳️ *احتلال فوري لـ {target_country}!*\n"
        f"📉 *المعنويات:* `{new_morale}%`\n"
        f"☠️ *كارثة إشعاعية لمدة 24 ساعة*\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

    try:
        await context.bot.send_message(
            target["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💥 *تعرضت لضربة هيدروجينية من `{user['country']}`!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💀 *خسرت `{destroyed:,}` جندي (99%)*\n"
            f"🏳️ *دولتك محتلة بالكامل!*\n"
            f"☠️ *تأثير إشعاعي لمدة 24 ساعة*\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
    except Exception:
        pass

    await _broadcast_nuke_event(context, user["country"], target_country, "هيدروجينية")

async def _broadcast_nuke_event(context, attacker_country: str, target_country: str, nuke_type: str):
    """إشعار دولي لجميع اللاعبين عند إلقاء قنبلة نووية"""
    global_msg = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🚨 *تحذير عالمي — حادثة نووية!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"☢️ *`{attacker_country}` ألقت قنبلة {nuke_type} على `{target_country}`!*\n"
        f"🌍 *العالم في حالة صدمة وذعر شديد!*\n"
        f"⚠️ *قد يتأثر استقرار المنطقة بأكملها.*\n"
        f"━━━━━━━━━━━━━━━━━━━━━"
    )

    try:
        users = await get_all_users()
        for u in users:
            if u["country"] in (attacker_country, target_country):
                continue
            try:
                await context.bot.send_message(u["user_id"], global_msg, parse_mode="Markdown")
            except Exception:
                pass
    except Exception:
        pass

    # الإعلان في مجموعات اللعبة
    try:
        import aiosqlite
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT group_id FROM active_groups") as cur:
                groups = await cur.fetchall()
        for (gid,) in groups:
            try:
                await context.bot.send_message(gid, global_msg, parse_mode="Markdown")
            except Exception:
                pass
    except Exception:
        pass

# ================================ المشروع البيولوجي ================================

async def bio_status_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("❌ *ليس لديك دولة.*", parse_mode="Markdown")
        return

    project = await get_bio_project(user["user_id"])
    buildings = await get_buildings(user["user_id"])
    has_lab = "مختبر_بيولوجي" in buildings and buildings["مختبر_بيولوجي"]["level"] >= 20

    BIO_MAX = 96
    TOX_MAX = 72
    b_done = BIO_MAX - project.get("bio_cycles", 0)
    t_done = TOX_MAX - project.get("toxin_cycles", 0)
    b_bar = _progress_bar(b_done, BIO_MAX)
    t_bar = _progress_bar(t_done, TOX_MAX)
    b_pct = _pct(b_done, BIO_MAX)
    t_pct = _pct(t_done, TOX_MAX)

    text = (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🧬 *المشروع البيولوجي — {user['country']}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔬 *المختبر البيولوجي:* {'✅ مستوى '+str(buildings['مختبر_بيولوجي']['level']) if has_lab else '❌ مطلوب مستوى 20+'}\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"🦠 *السلاح البيولوجي*\n"
        f"  📦 جاهز: `{project.get('bio_completed', 0)}`\n"
        f"  {b_bar} `{b_pct:.0f}%`\n"
        f"  ⏳ متبقي: `{_fmt_time_remaining(project.get('bio_cycles', 0)) if project.get('bio_cycles', 0) > 0 else '—'}`\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"☠️ *السم القاتل*\n"
        f"  📦 جاهز: `{project.get('toxin_completed', 0)}`\n"
        f"  {t_bar} `{t_pct:.0f}%`\n"
        f"  ⏳ متبقي: `{_fmt_time_remaining(project.get('toxin_cycles', 0)) if project.get('toxin_cycles', 0) > 0 else '—'}`\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💡 *الأوامر:*\n"
        f"• `تطوير سلاح_بيولوجي` — 600M ¥ | 8 ساعات\n"
        f"• `تطوير سم_قاتل` — 400M ¥ | 6 ساعات\n"
        f"• `استخدم سلاح_بيولوجي [دولة]`\n"
        f"• `استخدم سم_قاتل [دولة]`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")

async def develop_bio_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    buildings = await get_buildings(user["user_id"])
    if "مختبر_بيولوجي" not in buildings or buildings["مختبر_بيولوجي"]["level"] < 20:
        await update.message.reply_text(
            "❌ *تحتاج مختبر بيولوجي مستوى 20+ لتطوير الأسلحة البيولوجية.*",
            parse_mode="Markdown"
        )
        return

    project = await get_bio_project(user["user_id"])
    if project["bio_cycles"] > 0:
        remaining = _fmt_time_remaining(project["bio_cycles"])
        bar = _progress_bar(96 - project["bio_cycles"], 96)
        await update.message.reply_text(
            f"⚠️ *سلاح بيولوجي قيد التطوير!*\n"
            f"  {bar} `{_pct(96 - project['bio_cycles'], 96):.0f}%`\n"
            f"  ⏳ متبقي: `{remaining}`",
            parse_mode="Markdown"
        )
        return

    cost = 600_000_000
    if user["gold"] < cost:
        await update.message.reply_text(
            f"❌ *ذهب غير كافٍ!* تحتاج `{cost:,.0f} ¥`",
            parse_mode="Markdown"
        )
        return

    await deduct_gold(user["user_id"], cost)
    await update_bio_project(user["user_id"], bio_cycles=96, bio_completed=project.get("bio_completed", 0) + 1)
    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🧬 *بدأ تطوير السلاح البيولوجي!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 `-{cost:,.0f} ¥`\n"
        f"⏳ *المدة:* `8 ساعات`\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

async def develop_toxin_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    buildings = await get_buildings(user["user_id"])
    if "مختبر_بيولوجي" not in buildings or buildings["مختبر_بيولوجي"]["level"] < 20:
        await update.message.reply_text(
            "❌ *تحتاج مختبر بيولوجي مستوى 20+ لتطوير السموم.*",
            parse_mode="Markdown"
        )
        return

    project = await get_bio_project(user["user_id"])
    if project["toxin_cycles"] > 0:
        await update.message.reply_text("⚠️ *سم قاتل قيد التطوير بالفعل!*", parse_mode="Markdown")
        return

    cost = 400_000_000
    if user["gold"] < cost:
        await update.message.reply_text(f"❌ *ذهب غير كافٍ!* تحتاج `{cost:,.0f} ¥`", parse_mode="Markdown")
        return

    await deduct_gold(user["user_id"], cost)
    await update_bio_project(user["user_id"], toxin_cycles=72, toxin_completed=project.get("toxin_completed", 0) + 1)
    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"☠️ *بدأ تطوير السم القاتل!*\n"
        f"💰 `-{cost:,.0f} ¥`\n"
        f"⏳ *المدة:* `6 ساعات`\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )

async def use_bio_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `استخدم سلاح_بيولوجي [دولة]`", parse_mode="Markdown")
        return

    target_country = " ".join(args)
    target = await get_user_by_country(target_country)
    if not target:
        await update.message.reply_text(f"❌ *الدولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    project = await get_bio_project(user["user_id"])
    if project["bio_completed"] == 0:
        await update.message.reply_text("❌ *ليس لديك سلاح بيولوجي جاهز.*", parse_mode="Markdown")
        return

    destroyed = int(target["soldiers"] * 0.35)
    new_soldiers = max(0, target["soldiers"] - destroyed)
    await update_user(target["user_id"], soldiers=new_soldiers)
    await set_cooldown(target["user_id"], "recruit_ban", 28800)
    await update_bio_project(user["user_id"], bio_completed=project["bio_completed"] - 1)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🦠 *هجوم بيولوجي على {target_country}!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💀 *مدمَّر:* `{destroyed:,}` جندي (`35%`)\n"
        f"⛔ *منع التجنيد: 8 ساعات*\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )
    try:
        await context.bot.send_message(
            target["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🦠 *تعرضت لهجوم بيولوجي من `{user['country']}`!*\n"
            f"💀 *خسرت `{destroyed:,}` جندي (35%)*\n"
            f"⛔ *التجنيد ممنوع لمدة 8 ساعات*\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
    except Exception:
        pass

async def use_toxin_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        return

    args = context.args
    if not args:
        await update.message.reply_text("💡 *استخدم:* `استخدم سم_قاتل [دولة]`", parse_mode="Markdown")
        return

    target_country = " ".join(args)
    target = await get_user_by_country(target_country)
    if not target:
        await update.message.reply_text(f"❌ *الدولة `{target_country}` غير موجودة.*", parse_mode="Markdown")
        return

    project = await get_bio_project(user["user_id"])
    if project["toxin_completed"] == 0:
        await update.message.reply_text("❌ *ليس لديك سم قاتل جاهز.*", parse_mode="Markdown")
        return

    destroyed = int(target["soldiers"] * 0.25)
    stolen_gold = int(target["gold"] * 0.15)
    new_soldiers = max(0, target["soldiers"] - destroyed)
    await update_user(target["user_id"], soldiers=new_soldiers)
    await deduct_gold(target["user_id"], stolen_gold)
    await add_gold(user["user_id"], stolen_gold)
    await set_cooldown(target["user_id"], "farm_ban", 36000)
    await update_bio_project(user["user_id"], toxin_completed=project["toxin_completed"] - 1)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"☠️ *هجوم بالسم القاتل على {target_country}!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"💀 *مدمَّر:* `{destroyed:,}` جندي (`25%`)\n"
        f"💰 *مسروق:* `+{stolen_gold:,.0f} ¥` (`15%`)\n"
        f"⛔ *المزارع ممنوعة: 10 ساعات*\n"
        f"━━━━━━━━━━━━━━━━━━━━━",
        parse_mode="Markdown"
    )
    try:
        await context.bot.send_message(
            target["user_id"],
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"☠️ *تعرضت لهجوم بالسم القاتل من `{user['country']}`!*\n"
            f"💀 *خسرت `{destroyed:,}` جندي (25%)*\n"
            f"💸 *سُرق منك `{stolen_gold:,.0f} ¥` (15%)*\n"
            f"⛔ *الزراعة ممنوعة: 10 ساعات*\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
    except Exception:
        pass
