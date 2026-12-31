import asyncio, html, logging, os, re, sqlite3, time
import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters
from config import BOT_TOKEN, OWNER_ID

API = "https://php-38144.wasmer.app"
BRAND = "𝗫ɪʀᴜꜱ 𝐌ᴏᴅᴢ"
EMOJI = {"✅": "4958610528588008305", "❌": "4956612582816351459", "🚫": "4956337889593000947", "👑": "4958725487682650920", "🔑": "5193070340850327783", "🚀": "6129639980387015660", "🤖": "6129873536413605540", "🎯": "6113758226413524767", "🕒": "5789398817296096962", "💎": "4956269706987177066", "✨": "4956436416142771580", "🏠": "6091253577035032196", "➡️": "4956282853882069908", "👀": "4958801057632225440", "🚨": "6129532640564354033", "💬": "4956475826762679249", "🏆": "6156436440260549720", "🔧": "5404454290263681091", "🎀": "4956722293460960020", "📍": "4956416504674386959", "▶️": "4956583802240500602", "‼️": "4958534696645428119"}
PATTERN = re.compile("|".join(map(re.escape, sorted(EMOJI, key=len, reverse=True))))

# Railway volume ho to data wahan save hoga
db = sqlite3.connect(os.path.join(os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "."), "xirus.db"))
db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, status TEXT, joined TEXT);
CREATE TABLE IF NOT EXISTS logs(ts TEXT, event TEXT);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);""")

def sql(q, *a):
    with db:
        return db.execute(q, a).fetchall()

def log(event): sql("INSERT INTO logs VALUES(datetime('now'),?)", event)
def esc(v): return html.escape("—" if v is None else str(v))

# ---------- premium UI (normal emoji fallback) ----------
def premium(text):
    return PATTERN.sub(lambda m: f'<tg-emoji emoji-id="{EMOJI[m[0]]}">{m[0]}</tg-emoji>', text)

def button(emoji, label, data, style, level):
    if level == 0:
        return InlineKeyboardButton(f"{emoji} {label}", callback_data=data)
    extra = {"style": style}
    if level == 2 and emoji in EMOJI: extra["icon_custom_emoji_id"] = EMOJI[emoji]
    else: label = f"{emoji} {label}"
    return InlineKeyboardButton(label, callback_data=data, api_kwargs=extra)

async def out(send, text, rows=()):
    for level in (2, 1, 0):
        kb = InlineKeyboardMarkup([[button(*b, level) for b in r] for r in rows])
        try:
            return await send(text=premium(text) if level == 2 else text, parse_mode="HTML", reply_markup=kb)
        except BadRequest as err:
            if "not modified" in str(err): return
            if level == 0: raise

def btn(emoji, label, data, style="primary"): return (emoji, label, data, style)
HOME = [btn("🏠", "Menu", "menu")]
MENU = [[btn("🕒","Pending","users:PENDING:0"), btn("✅","Approved","users:APPROVED:0","success")],
        [btn("👀","All Users","users:ALL:0"), btn("🎯","API Stats","stats")],
        [btn("🔑","All Keys","keys:0"), btn("✨","Generate","gen","success")],
        [btn("🔧","Maintenance","maint","danger"), btn("💎","Backup","backup")],
        [btn("💬","Activity Logs","logs"), btn("🚀","Broadcast","ask_text:broadcast")],
        [btn("🎯","Check Key","ask_text:check"), btn("💎","Website Login","ask_text:login","success")],
        [btn("🚫","Logout","logout","danger")]]

# ---------- website API ----------
class ApiError(Exception): pass

class Site:
    http = csrf = None

    async def login(self, password):
        self.csrf = None
        self.http = httpx.AsyncClient(base_url=API, timeout=20, follow_redirects=True)
        try:
            await self.http.post("/index.php", data={"password": password, "login": "1"})
            page = (await self.http.get("/index.php")).text
        except httpx.HTTPError:
            raise ApiError("Website se connection nahi hua.")
        found = re.search(r"""const\s+csrf\s*=\s*["']([^"']+)""", page)
        if not found: raise ApiError("Login fail: password check karo.")
        self.csrf = found[1]
        await self.call("stats")

    async def call(self, action, payload=None):
        if not self.csrf: raise ApiError("Pehle Website Login button dabao.")
        warn = "" if action in ("stats","keys","devices") else " Result pakka nahi: dobara karne se pehle key list check karo."
        try:
            r = await self.http.post(f"/api.php?action={action}", json=payload or {}, headers={"X-CSRF-Token": self.csrf})
            data = r.json()
        except (httpx.HTTPError, ValueError):
            raise ApiError("API se sahi jawab nahi aaya." + warn)
        if r.status_code in (401, 403):
            self.csrf = None
            raise ApiError("Session expire. Website Login button dabao.")
        if r.status_code != 200 or not isinstance(data, dict) or data.get("success") is not True:
            msg = data.get("message") if isinstance(data, dict) else None
            raise ApiError(f"HTTP {r.status_code}: {msg or 'request fail'}")
        return data

site = Site()

def is_owner(u): return u.effective_user.id == OWNER_ID and u.effective_chat.type == "private"

# ---------- start and text input ----------
BAR = ReplyKeyboardMarkup([[KeyboardButton("🏠 Menu", api_kwargs={"style": "primary"})]],
                          resize_keyboard=True, is_persistent=True)

async def start(u, ctx):
    if u.effective_chat.type != "private": return
    reply = u.message.reply_text
    ctx.user_data.pop("wait", None)
    if is_owner(u):
        await reply("👇 Menu button hamesha neeche rahega.", reply_markup=BAR)
        return await out(reply, f"👑 <b>{BRAND}</b> Owner Panel", MENU)
    if sql("SELECT 1 FROM settings WHERE k='maint' AND v='1'"):
        return await out(reply, "🔧 Maintenance chal raha hai, baad mein aana.")
    user = u.effective_user
    row = sql("SELECT status FROM users WHERE id=?", user.id)
    status = row[0][0] if row else "PENDING"
    await out(reply, f"🎀 <b>{BRAND}</b>\nAapka status: <b>{status}</b>")
    if not row:
        sql("INSERT INTO users VALUES(?,?,?,date('now'))", user.id, user.full_name, status)
        log(f"new request {user.id}")
        await out(lambda **k: ctx.bot.send_message(OWNER_ID, **k),
            f"🚨 New request\n{esc(user.full_name)}\n<code>{user.id}</code>", actions(user.id))

def actions(uid):
    return [[btn("✅","Approve",f"set:APPROVED:{uid}","success"), btn("❌","Reject",f"set:REJECTED:{uid}","danger")],
            [btn("🚫","Block",f"set:BLOCKED:{uid}","danger"), btn("👀","Profile",f"user:{uid}")],
            [btn("❌","Remove",f"set:REMOVED:{uid}","danger")]]

PROMPTS = {"login": "💎 Website password bhejo.", "broadcast": "🚀 Broadcast message bhejo.",
           "check": "🎯 Key paste karo.", "hours": "🕒 Expiry hours number mein bhejo.",
           "devices": "🤖 Device limit number mein bhejo."}
CANCEL = [btn("❌","Cancel","menu","danger")]

def gen_screen(ctx):
    hours, limit = ctx.user_data.get("gen", (0, 0))
    ctx.user_data["pending"] = ("generate", {"expiry_hours": hours, "device_limit": limit})
    def pick(kind, value, label, now):
        return btn("✅" if value == now else "🔧", label, f"opt:{kind}:{value}", "success" if value == now else "primary")
    rows = [[pick("h", v, t, hours) for v, t in ((0,"Unlimited"),(24,"1 Day"))],
            [pick("h", v, t, hours) for v, t in ((168,"7 Days"),(720,"30 Days"))],
            [btn("🕒","Custom Hours","ask_text:hours")],
            [pick("d", v, t, limit) for v, t in ((0,"∞ Devices"),(1,"1"),(2,"2"),(5,"5"))],
            [btn("🤖","Custom Devices","ask_text:devices")],
            [btn("✅","Generate Key","do","success"), btn("❌","Cancel","menu","danger")]]
    return f"✨ <b>Nayi Key</b>\nExpiry hours: {hours}\nDevices: {limit}\n(0 = unlimited)", rows

async def text_input(u, ctx):
    if not is_owner(u): return await start(u, ctx)
    text = u.message.text.strip()
    send = lambda **k: ctx.bot.send_message(OWNER_ID, **k)
    if text == "🏠 Menu": return await start(u, ctx)
    wait = ctx.user_data.pop("wait", None)
    if wait == "login":
        try: await u.message.delete()
        except BadRequest: pass
        try:
            await site.login(text)
            await out(send, "✅ Website connected.", MENU)
        except ApiError as err:
            await out(send, f"❌ {esc(err)}", [[btn("🚀","Retry","ask_text:login","success")], HOME])
    elif wait == "broadcast":
        ctx.user_data["message"] = text
        await out(send, f"🚨 Sabhi approved users ko bhejein?\n\n{esc(text[:3000])}",
                  [[btn("✅","Send","send","success"), btn("❌","Cancel","menu","danger")]])
    elif wait == "check":
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                data = (await c.post(f"{API}/validate", json={"key": text})).json()
            result = "\n".join(f"{esc(k)}: {esc(v)}" for k, v in data.items())
        except (httpx.HTTPError, ValueError, AttributeError):
            result = "❌ Validate nahi ho paya."
        await out(send, result, [HOME])
    elif wait in ("hours", "devices"):
        if not (text.isascii() and text.isdigit()):
            ctx.user_data["wait"] = wait
            return await out(send, "❌ Sirf number bhejo.", [CANCEL])
        hours, limit = ctx.user_data.get("gen", (0, 0))
        ctx.user_data["gen"] = (int(text), limit) if wait == "hours" else (hours, int(text))
        await out(send, *gen_screen(ctx))
    else:
        await out(send, "👇 Button se chuno.", MENU)

# ---------- buttons ----------
async def click(u, ctx):
    q = u.callback_query
    if not is_owner(u):
        return await q.answer("Owner only", show_alert=True)
    await q.answer()
    cmd, *a = q.data.split(":")
    ctx.user_data.pop("wait", None)
    async def show(text, rows=()):
        await out(q.edit_message_text, text[:3500], [*rows, HOME])
    try:
        if cmd == "menu":
            await out(q.edit_message_text, f"👑 <b>{BRAND}</b> Owner Panel", MENU)
        elif cmd == "users":
            status, page = a[0], int(a[1])
            rows = sql("SELECT id,name FROM users WHERE ?='ALL' OR status=? LIMIT 9 OFFSET ?", status, status, page*8)
            kb = [[btn("👀", name, f"user:{uid}")] for uid, name in rows[:8]]
            if len(rows) > 8: kb.append([btn("➡️","Next",f"users:{status}:{page+1}")])
            await show(f"👀 {status} users", kb)
        elif cmd == "user":
            uid, name, status, joined = sql("SELECT * FROM users WHERE id=?", int(a[0]))[0]
            await show(f"👑 {esc(name)}\nID: <code>{uid}</code>\nStatus: {status}\nJoined: {joined}", actions(uid))
        elif cmd == "set":
            status, uid = a[0], int(a[1])
            sql("UPDATE users SET status=? WHERE id=?", status, uid); log(f"{status} {uid}")
            try: await out(lambda **k: ctx.bot.send_message(uid, **k), f"💎 Aapka status: <b>{status}</b>")
            except Exception: pass
            await show(f"✅ {uid} → {status}")
        elif cmd == "maint":
            on = not sql("SELECT 1 FROM settings WHERE k='maint' AND v='1'")
            sql("INSERT OR REPLACE INTO settings VALUES('maint',?)", str(int(on)))
            await show(f"🔧 Maintenance {'ON' if on else 'OFF'}")
        elif cmd == "backup":
            copy = sqlite3.connect("backup.db"); db.backup(copy); copy.close()
            with open("backup.db", "rb") as f:
                await ctx.bot.send_document(OWNER_ID, f, filename=f"xirus-{int(time.time())}.db")
            await show("✅ Backup bhej diya.")
        elif cmd == "logs":
            rows = sql("SELECT ts,event FROM logs ORDER BY rowid DESC LIMIT 20")
            await show("\n".join(esc(f"{t} {e}") for t, e in rows) or "Koi activity nahi.")
        elif cmd == "stats":
            stats = (await site.call("stats"))["stats"]
            await show("🏆 <b>API Stats</b>\n" + "\n".join(f"{esc(k)}: {esc(v)}" for k, v in stats.items()),
                       [[btn("🚀","Refresh","stats")]])
        elif cmd == "keys":
            page = int(a[0]); keys = (await site.call("keys"))["keys"]
            kb = [[btn("🔑", f"{k['key_id']} · {k.get('effective_status')}", f"key:{k['key_id']}")] for k in keys[page*8:page*8+8]]
            if len(keys) > page*8+8: kb.append([btn("➡️","Next",f"keys:{page+1}")])
            await show(f"🔑 Total keys: {len(keys)}", kb)
        elif cmd == "key":
            kid = a[0]
            key = next((k for k in (await site.call("keys"))["keys"] if k["key_id"] == kid), {})
            await show("\n".join(f"{esc(k)}: {esc(v)}" for k, v in key.items()) or "Key nahi mili.",
                [[btn("👀","Devices",f"devs:{kid}")],
                 [btn("🚫","Revoke",f"ask:revoke:{kid}","danger"), btn("✅","Restore",f"ask:restore:{kid}","success")],
                 [btn("❌","Delete",f"ask:delete:{kid}","danger")]])
        elif cmd == "devs":
            devs = (await site.call("devices", {"key_id": a[0]}))["devices"]
            ctx.user_data["devs"] = (a[0], devs)
            await show(f"📍 Devices: {len(devs)}", [[btn("🤖", f"{d.get('device_name')} · {d.get('status')}", f"dev:{i}")] for i, d in enumerate(devs[:50])])
        elif cmd == "dev":
            d = ctx.user_data["devs"][1][int(a[0])]
            await show("\n".join(f"{esc(k)}: {esc(v)}" for k, v in d.items()),
                [[btn("🚫","Revoke",f"ask:device_revoke:{a[0]}","danger"), btn("✅","Restore",f"ask:device_restore:{a[0]}","success")]])
        elif cmd in ("gen", "opt"):
            if cmd == "opt":
                hours, limit = ctx.user_data.get("gen", (0, 0))
                value = int(a[1])
                ctx.user_data["gen"] = (value, limit) if a[0] == "h" else (hours, value)
            text, rows = gen_screen(ctx)
            await out(q.edit_message_text, text, rows)
        elif cmd == "ask_text":
            ctx.user_data["wait"] = a[0]
            await out(q.edit_message_text, PROMPTS[a[0]], [CANCEL])
        elif cmd == "logout":
            site.csrf = site.http = None
            await show("✅ Logout ho gaya.")
        elif cmd == "send":
            message = ctx.user_data.pop("message", None)
            if not message: return await show("Bhejne ko kuch nahi.")
            ok = bad = 0
            for (uid,) in sql("SELECT id FROM users WHERE status='APPROVED'"):
                try:
                    await ctx.bot.send_message(uid, message); ok += 1
                except Exception:
                    bad += 1
            log(f"broadcast ok={ok} fail={bad}")
            await show(f"✅ Sent: {ok}\n❌ Failed: {bad}")
        elif cmd == "ask":
            action, x = a
            if action.startswith("device_"):
                kid, devs = ctx.user_data["devs"]
                payload = {"key_id": kid, "device_id": devs[int(x)]["device_id"]}
            else:
                payload = {"key_id": x}
            ctx.user_data["pending"] = (action, payload)
            note = "\n‼️ Permanent delete!" if action == "delete" else ""
            await show(f"🚨 Confirm {action}?\n{esc(payload)}{note}", [[btn("✅","Confirm","do","success"), btn("❌","Cancel","menu","danger")]])
        elif cmd == "do":
            pending = ctx.user_data.pop("pending", None)
            if not pending: return await show("Confirm karne ko kuch nahi.")
            action, payload = pending
            data = await site.call(action, payload)
            log(f"{action} {data.get('key_id', payload.get('key_id',''))}")
            if action == "generate":
                await show("✅ Abhi copy karo, ek hi baar dikhegi:\n" + "\n".join(
                    f"{k}: <code>{esc(data.get(k))}</code>" for k in ("key","key_id","expiry_hours","device_limit","status")))
            else:
                await show(f"✅ {esc(data.get('message', 'Ho gaya.'))}")
    except ApiError as err:
        await show(f"❌ {esc(err)}")
    except (KeyError, IndexError):
        await show("❌ Data purana ya adhura hai. Menu se dobara kholo.")

async def keep_alive(app):
    """Har 5 minute mein Telegram ko ek request."""
    while True:
        await asyncio.sleep(300)
        try: await app.bot.get_me()
        except Exception as err: logging.warning("keep-alive fail: %s", type(err).__name__)

async def on_start(app):
    app.bot_data["keep_alive"] = asyncio.create_task(keep_alive(app))

def main():
    if not BOT_TOKEN or not OWNER_ID: raise SystemExit("config.py mein BOT_TOKEN aur OWNER_ID bharo")
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = Application.builder().token(BOT_TOKEN).post_init(on_start).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_input))
    app.add_handler(CallbackQueryHandler(click))
    app.run_polling()

if __name__ == "__main__":
    main()
