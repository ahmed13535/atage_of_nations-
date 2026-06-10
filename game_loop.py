import random
import time
import logging
import aiosqlite
from telegram.ext import ContextTypes
from database import (
    get_all_users, update_user, get_buildings, add_gold, get_user,
    get_nuclear_project, update_nuclear_project,
    get_bio_project, update_bio_project
)
from config import BUILDINGS, BASE_INCOME, TAX_INTERVAL, DB_PATH

logger = logging.getLogger(__name__)

PROVINCE_INCOME_PER_CYCLE = 500_000  # دخل كل ولاية مدمجة لكل دورة ضريبية

# ================================ جمع الضرائب والإنتاج ================================
async def tax_collection(context: ContextTypes.DEFAULT_TYPE):
    """جمع الضرائب والإنتاج من المباني + دخل الولايات كل 10 دقائق"""
    users = await get_all_users()

    # حساب دخل الولايات المدمجة لكل دولة
    province_income = {}
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT owner_id, COUNT(*) as cnt FROM cities WHERE merged=1 GROUP BY owner_id"
            ) as cur:
                rows = await cur.fetchall()
                for owner_id, cnt in rows:
                    province_income[owner_id] = int(cnt) * PROVINCE_INCOME_PER_CYCLE
    except Exception as e:
        logger.warning(f"خطأ في حساب دخل الولايات: {e}")

    for user in users:
        if user["is_frozen"] or user["is_banned"]:
            continue

        buildings = await get_buildings(user["user_id"])
        income = BASE_INCOME
        food_prod = 1000
        energy_prod = 500

        for btype, bdata in buildings.items():
            level = bdata.get("level", 1)
            binfo = BUILDINGS.get(btype, {})
            if "gold_bonus" in binfo:
                income += income * binfo["gold_bonus"] * level
            if "food" in binfo:
                food_prod += binfo["food"] * level
            if "energy" in binfo:
                energy_prod += binfo["energy"] * level
            if "production" in binfo:
                income += binfo["production"] * 1000 * level

        tax_rate = 0.15
        income = int(income * (1 + tax_rate))

        # إضافة دخل الولايات المدمجة
        prov_inc = province_income.get(user["user_id"], 0)
        income += prov_inc

        # نفقات صيانة الجيش
        upkeep = int(
            user["soldiers"] * 0.1
            + user.get("tanks", 0) * 500
            + user.get("aircraft", 0) * 2000
        )
        net = income - upkeep
        new_gold = max(0, user["gold"] + net)
        new_food = min(user["food"] + food_prod, 9_999_999)
        new_energy = min(user["energy"] + energy_prod, 9_999_999)

        # تحسين المعنويات تدريجياً (بحد أقصى 100)
        morale_recovery = 1 if user.get("morale", 100) < 100 else 0

        update_kwargs = {"gold": new_gold, "food": new_food, "energy": new_energy}
        if morale_recovery:
            update_kwargs["morale"] = min(100, user.get("morale", 100) + morale_recovery)

        await update_user(user["user_id"], **update_kwargs)

        # إشعار بدخل الولايات (مرة واحدة كل 6 دورات تقريباً = ساعة)
        if prov_inc > 0 and random.random() < 0.16:
            province_count = province_income[user["user_id"]] // PROVINCE_INCOME_PER_CYCLE
            try:
                await context.bot.send_message(
                    user["user_id"],
                    f"🏙️ *دخل الولايات الدورية*\n"
                    f"💰 *+{prov_inc:,.0f} ¥* من `{province_count}` ولاية مدمجة",
                    parse_mode="Markdown"
                )
            except Exception:
                pass

# ================================ تحديث البورصة ================================
async def update_stock_market(context: ContextTypes.DEFAULT_TYPE):
    """تحديث أسعار البورصة كل ساعة"""
    from handlers.stock_market import update_stock_prices
    await update_stock_prices()
    logger.info("📈 تم تحديث أسعار البورصة")

# ================================ الكوارث العشوائية ================================
async def random_disasters(context: ContextTypes.DEFAULT_TYPE):
    """تشغيل كارثة عشوائية كل 30 دقيقة"""
    from handlers.disasters import trigger_random_disaster
    await trigger_random_disaster(context)
    logger.info("🌪️ تم تشغيل كارثة عشوائية")

# ================================ تقدم المشاريع النووية والبيولوجية ================================
async def advance_projects(context: ContextTypes.DEFAULT_TYPE):
    """تقدم مشاريع التخصيب والتطوير كل دقيقة"""
    users = await get_all_users()
    for user in users:
        if user.get("is_frozen") or user.get("is_banned"):
            continue

        # المشروع النووي
        nuke = await get_nuclear_project(user["user_id"])
        updated = False

        if nuke["atomic_cycles"] > 0:
            new_cycles = nuke["atomic_cycles"] - 1
            if new_cycles == 0:
                await update_nuclear_project(
                    user["user_id"],
                    atomic_cycles=0,
                    atomic_completed=nuke["atomic_completed"] + 1
                )
                try:
                    await context.bot.send_message(
                        user["user_id"],
                        f"━━━━━━━━━━━━━━━━━━━━━\n"
                        f"☢️ *اكتمل تخصيب القنبلة الذرية!*\n"
                        f"📦 *لديك الآن `{nuke['atomic_completed'] + 1}` قنبلة ذرية*\n"
                        f"💡 `اضرب قنبلة_ذرية [دولة]`\n"
                        f"━━━━━━━━━━━━━━━━━━━━━",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass
            else:
                await update_nuclear_project(user["user_id"], atomic_cycles=new_cycles)
            updated = True

        if nuke["hydrogen_cycles"] > 0:
            new_cycles = nuke["hydrogen_cycles"] - 1
            if new_cycles == 0:
                await update_nuclear_project(
                    user["user_id"],
                    hydrogen_cycles=0,
                    hydrogen_completed=nuke["hydrogen_completed"] + 1
                )
                try:
                    await context.bot.send_message(
                        user["user_id"],
                        f"━━━━━━━━━━━━━━━━━━━━━\n"
                        f"💥 *اكتمل تخصيب القنبلة الهيدروجينية!*\n"
                        f"📦 *لديك الآن `{nuke['hydrogen_completed'] + 1}` قنبلة هيدروجينية*\n"
                        f"💡 `اضرب قنبلة_هيدروجينية [دولة]`\n"
                        f"━━━━━━━━━━━━━━━━━━━━━",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass
            else:
                await update_nuclear_project(user["user_id"], hydrogen_cycles=new_cycles)
            updated = True

        if updated:
            await update_nuclear_project(user["user_id"], last_update=int(time.time()))

        # المشروع البيولوجي
        bio = await get_bio_project(user["user_id"])
        updated_bio = False

        if bio["bio_cycles"] > 0:
            new_cycles = bio["bio_cycles"] - 1
            if new_cycles == 0:
                await update_bio_project(
                    user["user_id"],
                    bio_cycles=0,
                    bio_completed=bio["bio_completed"] + 1
                )
                try:
                    await context.bot.send_message(
                        user["user_id"],
                        f"━━━━━━━━━━━━━━━━━━━━━\n"
                        f"🧬 *اكتمل تطوير السلاح البيولوجي!*\n"
                        f"📦 *لديك الآن `{bio['bio_completed'] + 1}` سلاح*\n"
                        f"💡 `استخدم سلاح_بيولوجي [دولة]`\n"
                        f"━━━━━━━━━━━━━━━━━━━━━",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass
            else:
                await update_bio_project(user["user_id"], bio_cycles=new_cycles)
            updated_bio = True

        if bio["toxin_cycles"] > 0:
            new_cycles = bio["toxin_cycles"] - 1
            if new_cycles == 0:
                await update_bio_project(
                    user["user_id"],
                    toxin_cycles=0,
                    toxin_completed=bio["toxin_completed"] + 1
                )
                try:
                    await context.bot.send_message(
                        user["user_id"],
                        f"━━━━━━━━━━━━━━━━━━━━━\n"
                        f"☠️ *اكتمل تطوير السم القاتل!*\n"
                        f"📦 *لديك الآن `{bio['toxin_completed'] + 1}` سم*\n"
                        f"💡 `استخدم سم_قاتل [دولة]`\n"
                        f"━━━━━━━━━━━━━━━━━━━━━",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass
            else:
                await update_bio_project(user["user_id"], toxin_cycles=new_cycles)
            updated_bio = True

        if updated_bio:
            await update_bio_project(user["user_id"], last_update=int(time.time()))

# ================================ إنتاج الأسلحة من المصانع ================================
async def weapon_manufacturing(context: ContextTypes.DEFAULT_TYPE):
    """إنتاج جنود تلقائي من المصانع كل ساعة"""
    users = await get_all_users()
    for user in users:
        if user.get("is_frozen") or user.get("is_banned"):
            continue
        buildings = await get_buildings(user["user_id"])
        if "مصنع" in buildings:
            level = buildings["مصنع"]["level"]
            bonus = level * 50
            await update_user(user["user_id"], soldiers=user["soldiers"] + bonus)

# ================================ التحقق من انتهاء الاتفاقيات ================================
async def check_treaty_expirations(context: ContextTypes.DEFAULT_TYPE):
    """التحقق من انتهاء الاتفاقيات الدبلوماسية وإشعار الأطراف"""
    now = int(time.time())
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            # اتفاقيات انتهت للتو (خلال آخر دورة)
            async with db.execute(
                """SELECT * FROM diplomatic_relations 
                   WHERE status='active' AND expires_at <= ? AND expires_at > ?""",
                (now, now - 600)  # 10 دقائق
            ) as cur:
                rows = await cur.fetchall()

            for row in rows:
                rel = dict(row)
                rel_type = rel["relation_type"]
                labels = {
                    "peace": "🕊️ معاهدة السلام",
                    "non_aggression": "🔒 اتفاقية عدم الاعتداء",
                    "trade": "📈 الاتفاقية التجارية"
                }
                label = labels.get(rel_type, "الاتفاقية")

                # إشعار الطرفين
                for uid in [rel["user_id"], rel["target_id"]]:
                    try:
                        partner_id = rel["target_id"] if uid == rel["user_id"] else rel["user_id"]
                        partner = await get_user(partner_id)
                        partner_name = partner["country"] if partner else "الطرف الآخر"
                        await context.bot.send_message(
                            uid,
                            f"⏰ *{label} مع `{partner_name}` انتهت!*\n"
                            f"⚔️ يمكن الآن شن هجمات متبادلة.",
                            parse_mode="Markdown"
                        )
                    except Exception:
                        pass

            # تحديث حالة الاتفاقيات المنتهية
            await db.execute(
                "UPDATE diplomatic_relations SET status='expired' WHERE status='active' AND expires_at <= ?",
                (now,)
            )
            await db.commit()
    except Exception as e:
        logger.warning(f"خطأ في فحص الاتفاقيات: {e}")

# ================================ تحديث الروح المعنوية أثناء الحروب ================================
async def update_war_progress(context: ContextTypes.DEFAULT_TYPE):
    """خفض الروح المعنوية للدول في حالة حرب كل 10 دقائق"""
    from database import get_wars_for_user
    users = await get_all_users()
    for user in users:
        if user.get("is_frozen") or user.get("is_banned"):
            continue
        wars = await get_wars_for_user(user["user_id"])
        if wars:
            morale = max(40, user.get("morale", 100) - 2)
            await update_user(user["user_id"], morale=morale)

# ================================ إعداد جميع المهام الدورية ================================
def setup_jobs(app):
    jq = app.job_queue
    if jq is None:
        logger.warning("JobQueue not available")
        return

    jq.run_repeating(tax_collection,          interval=TAX_INTERVAL, first=30)
    jq.run_repeating(weapon_manufacturing,    interval=3600,         first=600)
    jq.run_repeating(check_treaty_expirations, interval=600,         first=120)
    jq.run_repeating(update_war_progress,     interval=600,          first=60)
    jq.run_repeating(update_stock_market,     interval=3600,         first=300)
    jq.run_repeating(random_disasters,        interval=1800,         first=450)
    jq.run_repeating(advance_projects,        interval=60,           first=10)

    logger.info("✅ تم تفعيل جميع المهام الدورية (الاقتصاد، البورصة، الكوارث، المشاريع، الاتفاقيات، الولايات)")
