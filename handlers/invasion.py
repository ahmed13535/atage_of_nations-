import random
import time
import aiosqlite
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
from database import (
    get_user, get_user_by_country, update_user, get_cooldown, set_cooldown,
    occupy_city, update_occupation_progress, deduct_gold, get_all_provinces
)
from config import COUNTRIES, PROVINCES, DB_PATH

# ======================== خريطة الحدود ========================
BORDERS = {
    "ألمانيا":          {"فرنسا", "بولندا", "النمسا", "الدنمارك"},
    "فرنسا":            {"ألمانيا", "إسبانيا", "إيطاليا", "بريطانيا"},
    "إسبانيا":          {"فرنسا", "البرتغال"},
    "إيطاليا":          {"فرنسا", "النمسا"},
    "النمسا":           {"ألمانيا", "إيطاليا", "رومانيا"},
    "السويد":           {"النرويج", "فنلندا", "الدنمارك"},
    "فنلندا":           {"السويد", "النرويج", "روسيا"},
    "النرويج":          {"السويد", "فنلندا"},
    "بريطانيا":         {"فرنسا"},
    "بولندا":           {"ألمانيا", "روسيا", "رومانيا"},
    "الدنمارك":         {"ألمانيا", "السويد"},
    "رومانيا":          {"النمسا", "بولندا", "روسيا", "الدولة العثمانية"},
    "الدولة العثمانية": {"رومانيا", "روسيا"},
    "روسيا":            {"بولندا", "فنلندا", "رومانيا", "الدولة العثمانية"},
    "البرتغال":         {"إسبانيا"},
    "أيسلندا":          set(),
}

# تكلفة الغزو الأساسية ومتطلبات الجيش
INVASION_COST = 25_000
INVASION_ARMY_MIN = 300
CITY_INCOME_PER_CYCLE = 500_000   # دخل كل ولاية مدمجة لكل دورة
INVASION_COOLDOWN = 7200          # ساعتان بين كل غزو

def _progress_bar(pct: float, length: int = 10) -> str:
    filled = int(pct / 100 * length)
    return "█" * filled + "░" * (length - filled)

def _fmt_cooldown(secs: int) -> str:
    if secs <= 0:
        return "جاهز"
    h = secs // 3600
    m = (secs % 3600) // 60
    s = secs % 60
    if h > 0:
        return f"{h}س {m}د"
    if m > 0:
        return f"{m}د {s}ث"
    return f"{s}ث"

async def is_adjacent(attacker_country: str, defender_country: str) -> bool:
    if attacker_country == defender_country:
        return False
    return defender_country in BORDERS.get(attacker_country, set())

async def _get_cities_of_country(country: str) -> list[dict]:
    """جلب مدن دولة من قاعدة البيانات (شاملة الولايات المدمجة)"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM cities WHERE country=? ORDER BY city_name",
            (country,)
        ) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

async def _get_city_by_name(city_name: str) -> dict | None:
    """جلب مدينة بأي country"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM cities WHERE city_name=?", (city_name,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

async def _get_city_owned_by(city_name: str, user_id: int) -> dict | None:
    """جلب مدينة محتلة من قِبَل user_id"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM cities WHERE city_name=? AND owner_id=?",
            (city_name, user_id)
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

# ======================== عرض المدن المتاحة للغزو ========================
async def invasion_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("❌ *ليس لديك دولة.* ابدأ بـ `/start`", parse_mode="Markdown")
        return

    args = context.args
    if not args:
        neighbors = BORDERS.get(user["country"], set())
        neighbor_txt = " | ".join(f"`{n}`" for n in neighbors) if neighbors else "لا توجد دول مجاورة"
        cd = await get_cooldown(user["user_id"], "city_attack")
        await update.message.reply_text(
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"⚔️ *نظام الغزو — {user['country']}*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌍 *دولك المجاورة:* {neighbor_txt}\n"
            f"⏳ *وقت التهدئة:* `{_fmt_cooldown(cd)}`\n"
            f"➖➖➖➖➖➖➖➖➖➖\n"
            f"💡 *الاستخدام:* `غزو [دولة]`\n"
            f"📌 *مثال:* `غزو فرنسا`\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
        return

    target_country = " ".join(args)

    # التحقق من التجاور
    if not await is_adjacent(user["country"], target_country):
        neighbors = BORDERS.get(user["country"], set())
        await update.message.reply_text(
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"⚠️ *لا يمكنك غزو `{target_country}`!*\n"
            f"📍 هذه الدولة لا تحد أراضيك.\n"
            f"🌍 *دولك المجاورة:*\n"
            + "\n".join(f"  • `{n}`" for n in BORDERS.get(user["country"], set())) + "\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )
        return

    # التحقق من الكول داون
    cd = await get_cooldown(user["user_id"], "city_attack")
    if cd > 0:
        await update.message.reply_text(
            f"⏳ *أنت في فترة التهدئة!*\n"
            f"🕐 *الوقت المتبقي:* `{_fmt_cooldown(cd)}`\n"
            f"⚔️ *كل غزو يتطلب انتظار ساعتين.*",
            parse_mode="Markdown"
        )
        return

    # جلب مدن الدولة المستهدفة من قاعدة البيانات
    cities = await _get_cities_of_country(target_country)
    if not cities:
        await update.message.reply_text(f"❌ *لا توجد مدن مسجلة لدولة `{target_country}`.*", parse_mode="Markdown")
        return

    buttons = []
    for city in cities:
        city_name = city["city_name"]
        owner_id = city.get("owner_id") or 0
        merged = city.get("merged", 0)
        progress = city.get("occupation_progress", 0) or 0

        # تخطي المدن المدمجة التي تعود لي
        if owner_id == user["user_id"] and merged:
            continue

        if owner_id and owner_id != user["user_id"]:
            owner = await get_user(owner_id)
            owner_name = owner["country"] if owner else "دولة غير معروفة"
            if merged:
                label = f"🏳️ {city_name} [ولاية {owner_name}] {_progress_bar(100)}"
            else:
                bar = _progress_bar(progress)
                label = f"⚔️ {city_name} [{owner_name}] {bar} {progress:.0f}%"
        elif owner_id == user["user_id"] and not merged:
            bar = _progress_bar(progress)
            label = f"🚩 {city_name} [محتلة] {bar} {progress:.0f}%"
        else:
            label = f"🏙️ {city_name}"

        buttons.append([InlineKeyboardButton(label, callback_data=f"invade_city_{target_country}_{city_name}")])

    if not buttons:
        await update.message.reply_text(
            f"⚠️ *لا توجد مدن متاحة للغزو في `{target_country}`.*",
            parse_mode="Markdown"
        )
        return

    buttons.append([InlineKeyboardButton("🔙 رجوع", callback_data="military_back")])

    target_user = await get_user_by_country(target_country)
    defenders = f"`{target_user.get('soldiers', 0):,}` جندي" if target_user else "غير محددة"

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🗺️ *غزو `{target_country}`*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🛡️ *المدافع:* {defenders}\n"
        f"👥 *جيشك:* `{user['soldiers']:,}` جندي\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"اختر المدينة التي تريد غزوها:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(buttons)
    )

# ======================== تنفيذ الهجوم ========================
async def attack_city_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    parts = data.split("_", 3)  # invade_city_[country]_[cityname]
    if len(parts) < 4:
        await query.edit_message_text("❌ *خطأ في البيانات.*", parse_mode="Markdown")
        return

    target_country = parts[2]
    city_name = parts[3]

    user = await get_user(query.from_user.id)
    if not user:
        await query.edit_message_text("❌ *ليس لديك دولة.*", parse_mode="Markdown")
        return

    # التحقق من التجاور
    if not await is_adjacent(user["country"], target_country):
        await query.edit_message_text(
            f"⚠️ *`{target_country}` لا تحد أراضيك!*",
            parse_mode="Markdown"
        )
        return

    # التحقق من الكول داون (2 ساعة)
    cd = await get_cooldown(user["user_id"], "city_attack")
    if cd > 0:
        await query.edit_message_text(
            f"⏳ *فترة التهدئة لم تنتهِ بعد!*\n"
            f"🕐 *الوقت المتبقي:* `{_fmt_cooldown(cd)}`\n"
            f"⚔️ *كل غزو يتطلب انتظار ساعتين.*",
            parse_mode="Markdown"
        )
        return

    # جلب المدينة من قاعدة البيانات
    db_city = await _get_city_by_name(city_name)
    if not db_city:
        await query.edit_message_text(f"❌ *مدينة `{city_name}` غير موجودة.*", parse_mode="Markdown")
        return

    # ضمان أن المدينة تتبع نفس target_country
    if db_city.get("country") != target_country:
        await query.edit_message_text(
            f"❌ *مدينة `{city_name}` لا تتبع `{target_country}` حالياً.*",
            parse_mode="Markdown"
        )
        return

    owner_id = db_city.get("owner_id") or 0

    # لا يمكن مهاجمة مدينتك المدمجة
    if owner_id == user["user_id"] and db_city.get("merged"):
        await query.edit_message_text("⚠️ *هذه المدينة ولايتك المدمجة بالفعل!*", parse_mode="Markdown")
        return

    # التأكد من وجود جيش كافٍ
    if user["soldiers"] < INVASION_ARMY_MIN:
        await query.edit_message_text(
            f"❌ *جيشك صغير جداً للغزو!*\n"
            f"👥 *تحتاج على الأقل:* `{INVASION_ARMY_MIN:,}` جندي\n"
            f"👥 *جيشك الحالي:* `{user['soldiers']:,}`",
            parse_mode="Markdown"
        )
        return

    # تحديد المدافع
    if owner_id and owner_id != user["user_id"]:
        # مدينة مملوكة لشخص آخر
        defender = await get_user(owner_id)
        if not defender:
            await query.edit_message_text("❌ *خطأ: لا يمكن تحديد المدافع.*", parse_mode="Markdown")
            return

        result = _calculate_battle(user, defender, db_city)
        await set_cooldown(user["user_id"], "city_attack", INVASION_COOLDOWN)

        new_atk = max(0, user["soldiers"] - result["attacker_losses"])
        new_def = max(0, defender["soldiers"] - result["defender_losses"])
        await update_user(user["user_id"], soldiers=new_atk)
        await update_user(defender["user_id"], soldiers=new_def)

        new_progress = min(100.0, (db_city.get("occupation_progress") or 0) + result["progress_gain"])
        await update_occupation_progress(city_name, target_country, new_progress)

        # تحديث لون المدينة
        atk_color = COUNTRIES.get(user["country"], {}).get("color", (180, 50, 50))
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE cities SET color_r=?, color_g=?, color_b=?, owner_id=? WHERE city_name=? AND country=?",
                (atk_color[0], atk_color[1], atk_color[2], user["user_id"], city_name, target_country)
            )
            await db.commit()

        bar = _progress_bar(new_progress)
        win_icon = "✅" if result["attacker_wins"] else "❌"

        if new_progress >= 100:
            await occupy_city(city_name, target_country, user["user_id"], 100)
            result_text = (
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🏴 *احتللت {city_name} بالكامل!*\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"📊 {bar} `100%`\n"
                f"💥 *خسائرك:* `{result['attacker_losses']:,}` جندي\n"
                f"💀 *خسائر {defender['country']}:* `{result['defender_losses']:,}` جندي\n"
                f"➖➖➖➖➖➖➖➖➖➖\n"
                f"💡 *الآن يمكنك دمجها:* `دمج {city_name}`\n"
                f"⏳ *فترة التهدئة:* `{_fmt_cooldown(INVASION_COOLDOWN)}`\n"
                f"━━━━━━━━━━━━━━━━━━━━━"
            )
        else:
            result_text = (
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"{win_icon} *معركة {city_name}*\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"📊 *التقدم:* {bar} `{new_progress:.1f}%`\n"
                f"📈 *مكسب هذا الهجوم:* `+{result['progress_gain']:.1f}%`\n"
                f"➖➖➖➖➖➖➖➖➖➖\n"
                f"💥 *خسائرك:* `{result['attacker_losses']:,}` جندي\n"
                f"💀 *خسائر {defender['country']}:* `{result['defender_losses']:,}` جندي\n"
                f"👥 *جيشك الآن:* `{new_atk:,}`\n"
                f"➖➖➖➖➖➖➖➖➖➖\n"
                f"⏳ *فترة التهدئة:* `{_fmt_cooldown(INVASION_COOLDOWN)}`\n"
                f"━━━━━━━━━━━━━━━━━━━━━"
            )

        await query.edit_message_text(result_text, parse_mode="Markdown")

        # إشعار المدافع
        try:
            defender_msg = (
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🚨 *هجوم على مدينتك `{city_name}`!*\n"
                f"⚔️ *المهاجم:* `{user['country']}`\n"
                f"📊 *نسبة الاحتلال:* {bar} `{new_progress:.1f}%`\n"
                f"💀 *خسائرك:* `{result['defender_losses']:,}` جندي\n"
                f"🛡️ *جيشك الآن:* `{new_def:,}`\n"
            )
            if new_progress >= 100:
                defender_msg += f"⚠️ *خطر: المدينة محتلة بالكامل! سارع بالدفاع!*\n"
            defender_msg += "━━━━━━━━━━━━━━━━━━━━━"
            await context.bot.send_message(defender["user_id"], defender_msg, parse_mode="Markdown")
        except Exception:
            pass

    else:
        # مدينة حرة (أو محتلة جزئياً بدون مالك)
        if user["gold"] < INVASION_COST:
            await query.edit_message_text(
                f"❌ *لا يمكنك الغزو!*\n"
                f"💰 *تحتاج:* `{INVASION_COST:,} ¥`\n"
                f"👥 *و:* `{INVASION_ARMY_MIN:,}` جندي",
                parse_mode="Markdown"
            )
            return

        await deduct_gold(user["user_id"], INVASION_COST)
        loss = random.randint(int(user["soldiers"] * 0.03), int(user["soldiers"] * 0.08))
        await update_user(user["user_id"], soldiers=max(0, user["soldiers"] - loss))
        await set_cooldown(user["user_id"], "city_attack", INVASION_COOLDOWN)

        atk_color = COUNTRIES.get(user["country"], {}).get("color", (180, 50, 50))
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE cities SET color_r=?, color_g=?, color_b=?, owner_id=?, occupation_progress=100, is_occupied=1 WHERE city_name=? AND country=?",
                (atk_color[0], atk_color[1], atk_color[2], user["user_id"], city_name, target_country)
            )
            await db.commit()

        await query.edit_message_text(
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🏴 *احتللت {city_name} بسهولة!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💰 *تكلفة الغزو:* `-{INVASION_COST:,} ¥`\n"
            f"💥 *خسائر الجيش:* `-{loss:,}` جندي\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"💡 *استخدم:* `دمج {city_name}` لدمجها نهائياً\n"
            f"⏳ *فترة التهدئة:* `{_fmt_cooldown(INVASION_COOLDOWN)}`\n"
            f"━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="Markdown"
        )

        # إشعار صاحب الأرض الأصلي إن وجد
        original = db_city.get("original_country")
        if original and original != target_country:
            orig_user = await get_user_by_country(original)
            if orig_user and orig_user["user_id"] != user["user_id"]:
                try:
                    await context.bot.send_message(
                        orig_user["user_id"],
                        f"⚠️ *مدينتك الأصلية `{city_name}` احتُلت من قِبَل `{user['country']}`!*",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass

def _calculate_battle(attacker: dict, defender: dict, city: dict) -> dict:
    atk_power = (
        attacker["soldiers"] * 1.0
        + attacker.get("tanks", 0) * 25
        + attacker.get("artillery", 0) * 50
        + attacker.get("warplanes", 0) * 80
    ) * attacker.get("damage_bonus", 1.0) * (attacker.get("morale", 80) / 100)

    def_power = (
        defender["soldiers"] * 1.2
        + defender.get("tanks", 0) * 30
        + defender.get("artillery", 0) * 55
        + defender.get("warplanes", 0) * 90
    ) * defender.get("defense_bonus", 1.0) * (defender.get("morale", 80) / 100)

    # تعزيز الدفاع بقلاع المدينة
    city_defense = (city.get("occupation_progress") or 0) * 0.3
    def_power *= (1 + city_defense / 100)

    atk_power *= random.uniform(0.85, 1.15)
    def_power *= random.uniform(0.85, 1.15)

    attacker_wins = atk_power > def_power
    ratio = atk_power / max(def_power, 1)

    if attacker_wins:
        atk_loss_pct = random.uniform(0.04, 0.12)
        def_loss_pct = random.uniform(0.10, 0.28)
        progress_gain = min(35.0, ratio * 12)
    else:
        atk_loss_pct = random.uniform(0.12, 0.28)
        def_loss_pct = random.uniform(0.04, 0.10)
        progress_gain = max(0.0, ratio * 3 - 4)

    return {
        "attacker_wins": attacker_wins,
        "attacker_losses": int(attacker["soldiers"] * atk_loss_pct),
        "defender_losses": int(defender["soldiers"] * def_loss_pct),
        "progress_gain": progress_gain,
    }

# ======================== دمج المدينة المحتلة ========================
async def merge_city_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("❌ *ليس لديك دولة.*", parse_mode="Markdown")
        return

    args = context.args
    if not args:
        await update.message.reply_text(
            "💡 *استخدم:* `دمج [مدينة]`\n📌 *مثال:* `دمج باريس`",
            parse_mode="Markdown"
        )
        return

    city_name = " ".join(args)

    # البحث عن المدينة التي يملكها هذا المستخدم
    db_city = await _get_city_owned_by(city_name, user["user_id"])
    if not db_city:
        await update.message.reply_text(
            f"⚠️ *أنت لا تحتل مدينة `{city_name}` حالياً.*\n"
            f"💡 هجم على المدينة أولاً حتى تصل نسبة الاحتلال إلى 100%.",
            parse_mode="Markdown"
        )
        return

    if db_city.get("merged"):
        await update.message.reply_text(f"⚠️ *مدينة `{city_name}` مدمجة بالفعل في دولتك.*", parse_mode="Markdown")
        return

    if (db_city.get("occupation_progress") or 0) < 100:
        bar = _progress_bar(db_city.get("occupation_progress") or 0)
        await update.message.reply_text(
            f"⚠️ *مدينة `{city_name}` لم تُحتل بالكامل بعد.*\n"
            f"📊 *نسبة الاحتلال:* {bar} `{db_city.get('occupation_progress', 0):.1f}%`\n"
            f"💡 استمر في الهجوم حتى 100%",
            parse_mode="Markdown"
        )
        return

    original_country = db_city.get("original_country") or db_city.get("country")
    old_country = db_city.get("country")

    # الدمج: تغيير country إلى دولة المحتل + وضع merged=1
    atk_color = COUNTRIES.get(user["country"], {}).get("color", (180, 50, 50))
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """UPDATE cities SET 
                merged=1, 
                country=?,
                color_r=?, color_g=?, color_b=?,
                occupation_progress=100
            WHERE city_name=? AND owner_id=?""",
            (user["country"], atk_color[0], atk_color[1], atk_color[2], city_name, user["user_id"])
        )
        await db.commit()

    await update_user(user["user_id"], xp=user.get("xp", 0) + 150)

    await update.message.reply_text(
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🏳️ *تم دمج {city_name} في دولتك!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🌍 *أصبحت ولاية رسمية في `{user['country']}`*\n"
        f"📍 *أصلها:* `{original_country}`\n"
        f"💰 *الدخل:* `+{CITY_INCOME_PER_CYCLE:,.0f} ¥` لكل دورة\n"
        f"✨ *+150 XP*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚔️ *يمكن لـ `{original_country}` استعادتها بالغزو!*",
        parse_mode="Markdown"
    )

    # إشعار صاحب الأرض الأصلي
    if original_country and original_country != user["country"]:
        orig_user = await get_user_by_country(original_country)
        if orig_user:
            try:
                await context.bot.send_message(
                    orig_user["user_id"],
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🚨 *`{city_name}` أصبحت ولاية رسمية في `{user['country']}`!*\n"
                    f"⚔️ يمكنك استعادتها بـ `غزو {user['country']}`\n"
                    f"━━━━━━━━━━━━━━━━━━━━━",
                    parse_mode="Markdown"
                )
            except Exception:
                pass

    # إشعار عام في مجموعات اللعبة
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT group_id FROM active_groups") as cur:
                groups = await cur.fetchall()
        for (gid,) in groups:
            try:
                await context.bot.send_message(
                    gid,
                    f"🏳️ *حدث تاريخي!*\n"
                    f"`{user['country']}` ضمّت `{city_name}` كولاية رسمية!\n"
                    f"📍 أصلها: `{original_country}`",
                    parse_mode="Markdown"
                )
            except Exception:
                pass
    except Exception:
        pass
