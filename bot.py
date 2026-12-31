import asyncio, html, io, logging, os, re, sqlite3, time
from PIL import Image, ImageDraw, ImageFont
import httpx
from telegram import CopyTextButton, InputMediaPhoto, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup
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
CREATE TABLE IF NOT EXISTS keys(key_id TEXT PRIMARY KEY, key TEXT);
CREATE TABLE IF NOT EXISTS logs(ts TEXT, event TEXT);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);""")

def sql(q, *a):
    with db:
        return db.execute(q, a).fetchall()

def log(event): sql("INSERT INTO logs VALUES(datetime('now'),?)", event)
def esc(v): return html.escape("—" if v is None else str(v))

# ---------- XIRUS font ----------
SMALL = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ")
BOLD = str.maketrans({**{chr(65+i): chr(0x1D5D4+i) for i in range(26)}, **{str(i): chr(0x1D7EC+i) for i in range(10)}})
# keys, IDs, code blocks, tags and entities stay exact
KEEP = re.compile(r"(<code>.*?</code>|<[^>]+>|&#?\w+;|XM-\w+|XIRUS_\w+)", re.S)
def fancy(text):
    return "".join(p if i % 2 else p.translate(BOLD).translate(SMALL) for i, p in enumerate(KEEP.split(text)))

# ---------- premium UI (normal emoji fallback) ----------
def premium(text):
    return PATTERN.sub(lambda m: f'<tg-emoji emoji-id="{EMOJI[m[0]]}">{m[0]}</tg-emoji>', text)

def button(emoji, label, data, style, level):
    label = fancy(label)
    if data.startswith("copy:"):
        return InlineKeyboardButton(f"{emoji} {label}", copy_text=CopyTextButton(data[5:]),
                                    api_kwargs={"style": style} if level else None)
    if level == 0:
        return InlineKeyboardButton(f"{emoji} {label}", callback_data=data)
    extra = {"style": style}
    if level == 2 and emoji in EMOJI: extra["icon_custom_emoji_id"] = EMOJI[emoji]
    else: label = f"{emoji} {label}"
    return InlineKeyboardButton(label, callback_data=data, api_kwargs=extra)

# ---------- image cards ----------
def card(title, progress=None):
    W, H = 1000, 500
    gold, pink, brown = (232,196,118), (246,184,200), (62,35,26)
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):  # chocolate to black
        d.line([(0, y), (W, y)], fill=tuple(int(c * (1 - y / H) + 10 * y / H) for c in brown))
    d.rounded_rectangle([24, 24, W-24, H-24], 36, outline=gold, width=4)
    d.rounded_rectangle([40, 40, W-40, H-40], 26, outline=pink, width=2)
    def write(y, text, size, color):
        font = ImageFont.load_default(size=size)
        while d.textlength(text, font=font) > W-120 and size > 20:
            size -= 4; font = ImageFont.load_default(size=size)
        d.text((W/2, y), text, font=font, fill=color, anchor="mm", stroke_width=1, stroke_fill=color)
    write(140, "X I R U S   M O D Z", 66, gold)
    d.line([(300, 205), (700, 205)], fill=pink, width=3)
    write(300, title.upper(), 54, (255,255,255))
    if progress is None:
        write(410, "PREMIUM KEY MANAGEMENT", 26, pink)
    else:
        d.rounded_rectangle([250, 390, 750, 420], 15, outline=gold, width=3)
        d.rounded_rectangle([256, 396, 256 + 488 * progress // 100, 414], 9, fill=pink)
    buf = io.BytesIO(); img.save(buf, "PNG"); buf.seek(0)
    return buf

def title_of(text):
    first = re.sub(r"<[^>]+>", "", text.split("\n")[0])
    words = re.sub(r"[^A-Za-z ]", " ", first).split()
    return " ".join(words[:4]) or "Owner Panel"

def clip(text):
    """Photo caption limit 1024: poori lines hi kaato."""
    lines, size = [], 0
    for line in text.split("\n"):
        size += len(html.unescape(re.sub(r"<[^>]+>", "", line))) + 1
        if size > 1000:
            lines.append("…"); break
        lines.append(line)
    return "\n".join(lines)

def sender(bot, chat):
    async def send(text, title, progress=None, **kw):
        return await bot.send_photo(chat, card(title, progress), caption=clip(text), **kw)
    return send

def editor(message):
    async def edit(text, title, progress=None, parse_mode="HTML", reply_markup=None):
        media = InputMediaPhoto(card(title, progress), caption=clip(text), parse_mode=parse_mode)
        return await message.edit_media(media, reply_markup=reply_markup)
    return edit

async def processing(send):
    await out(send, "⏳ <b>Processing</b>\nPlease wait...", title="Processing", progress=60)

async def out(send, text, rows=(), title=None, progress=None):
    title = title or title_of(text)
    text = fancy(text)
    for level in (2, 1, 0):
        kb = InlineKeyboardMarkup([[button(*b, level) for b in r] for r in rows])
        try:
            return await send(text=premium(text) if level == 2 else text, parse_mode="HTML", reply_markup=kb, title=title, progress=progress)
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
class ApiError(Exception):
    def __init__(self, kind, detail):
        super().__init__(f"Error type: {kind}\n{detail}")

class Site:
    http = csrf = None

    async def login(self, password):
        self.csrf = None
        self.http = httpx.AsyncClient(base_url=API, timeout=20, follow_redirects=True)
        try:
            await self.http.post("/index.php", data={"password": password, "login": "1"})
            page = (await self.http.get("/index.php")).text
        except httpx.HTTPError as err:
            raise ApiError(type(err).__name__, "Could not connect to the website.")
        found = re.search(r"""const\s+csrf\s*=\s*["']([^"']+)""", page)
        if not found: raise ApiError("LOGIN_FAILED", "No CSRF token found. Check the password.")
        self.csrf = found[1]
        await self.call("stats")

    async def call(self, action, payload=None):
        if not self.csrf: raise ApiError("NOT_LOGGED_IN", "Tap Website Login first.")
        warn = "" if action in ("stats","keys","devices") else "\nResult uncertain: check All Keys before retrying."
        try:
            r = await self.http.post(f"/api.php?action={action}", json=payload or {}, headers={"X-CSRF-Token": self.csrf})
            data = r.json()
        except httpx.HTTPError as err:
            raise ApiError(type(err).__name__, f"Request failed.{warn}")
        except ValueError:
            raise ApiError("INVALID_JSON", f"HTTP {r.status_code}{warn}")
        if r.status_code in (401, 403):
            self.csrf = None
            msg = data.get("message") if isinstance(data, dict) else None
            raise ApiError(f"HTTP {r.status_code}", f"{msg or 'Access denied'}\nTap Website Login again.")
        if not r.is_success or not isinstance(data, dict) or data.get("success") is not True:
            msg = data.get("message") if isinstance(data, dict) else None
            raise ApiError(f"HTTP {r.status_code}", f"{msg or 'Request failed'}{warn if r.status_code >= 500 else ''}")
        return data

site = Site()

def is_owner(u): return u.effective_user.id == OWNER_ID and u.effective_chat.type == "private"

# ---------- start and text input ----------
BAR = ReplyKeyboardMarkup([[KeyboardButton(fancy("🏠 Menu"), api_kwargs={"style": "primary"})]],
                          resize_keyboard=True, is_persistent=True)

HELLO = f"✨━━━━━━━━━━━━✨\n👑 <b>{BRAND}</b> 👑\n✨━━━━━━━━━━━━✨\n\n💎 Premium Key Management\n🚀 Owner Panel: choose an option below"

async def start(u, ctx):
    if u.effective_chat.type != "private": return
    reply = u.message.reply_text
    ctx.user_data.pop("wait", None)
    if is_owner(u):
        await reply(fancy("✨ Menu button is always below."), reply_markup=BAR)
        send = sender(ctx.bot, u.effective_chat.id)
        msg = await out(send, "✨ <b>Loading</b>", title="Loading", progress=20)
        for step in (60, 100):
            await asyncio.sleep(0.5)
            await out(editor(msg), "✨ <b>Loading</b>", title="Loading", progress=step)
        return await out(editor(msg), HELLO, MENU, title="Welcome")
    if sql("SELECT 1 FROM settings WHERE k='maint' AND v='1'"):
        return await out(sender(ctx.bot, u.effective_chat.id), "🔧 Maintenance in progress. Please come back later.")
    user = u.effective_user
    row = sql("SELECT status FROM users WHERE id=?", user.id)
    status = row[0][0] if row else "PENDING"
    await out(sender(ctx.bot, u.effective_chat.id), f"🎀 <b>{BRAND}</b>\nYour status: <b>{status}</b>")
    if not row:
        sql("INSERT INTO users VALUES(?,?,?,date('now'))", user.id, user.full_name, status)
        log(f"new request {user.id}")
        await out(sender(ctx.bot, OWNER_ID),
            f"🚨 New request\n{esc(user.full_name)}\n<code>{user.id}</code>", actions(user.id))

def actions(uid):
    return [[btn("✅","Approve",f"set:APPROVED:{uid}","success"), btn("❌","Reject",f"set:REJECTED:{uid}","danger")],
            [btn("🚫","Block",f"set:BLOCKED:{uid}","danger"), btn("👀","Profile",f"user:{uid}")],
            [btn("❌","Remove",f"set:REMOVED:{uid}","danger")]]

PROMPTS = {"login": "💎 Send the website password.", "broadcast": "🚀 Send the broadcast message.",
           "check": "🎯 Paste the key.", "hours": "🕒 Send expiry hours as a number.",
           "devices": "🤖 Send the device limit as a number."}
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
    return f"✨ <b>New Key</b>\nExpiry hours: {hours}\nDevices: {limit}\n(0 = unlimited)", rows

async def text_input(u, ctx):
    if not is_owner(u): return await start(u, ctx)
    text = u.message.text.strip()
    send = sender(ctx.bot, OWNER_ID)
    if text == fancy("🏠 Menu"): return await start(u, ctx)
    wait = ctx.user_data.pop("wait", None)
    if wait == "login":
        try: await u.message.delete()
        except BadRequest: pass
        try:
            await site.login(text)
            await out(send, "✅ Website connected.", MENU)
        except ApiError as err:
            await out(send, f"❌ <b>Request Failed</b>\n<code>{esc(err)}</code>", [[btn("🚀","Retry","ask_text:login","success")], HOME])
    elif wait == "broadcast":
        ctx.user_data["message"] = text
        await out(send, f"🚨 Send to all approved users?\n\n<code>{esc(text[:3000])}</code>",
                  [[btn("✅","Send","send","success"), btn("❌","Cancel","menu","danger")]])
    elif wait == "check":
        msg = await out(send, "⏳ <b>Processing</b>", title="Processing", progress=50)
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as c:
                r = await c.post(f"{API}/validate", json={"key": text.strip("` ")})
            data = r.json()
            if not isinstance(data, dict): raise ValueError
            result = "🎯 <b>Key Check</b>\n" + "\n".join(f"{esc(k)}: <code>{esc(v)}</code>" for k, v in data.items())
        except httpx.HTTPError as err:
            result = f"❌ <b>Validation Failed</b>\n<code>Error type: {type(err).__name__}</code>"
        except ValueError:
            kind = r.headers.get("content-type", "unknown")
            hint = "\nThe website returned a page, not JSON. The /validate route is not set up on the server." if "html" in kind else ""
            result = f"❌ <b>Validation Failed</b>\n<code>Error type: INVALID_JSON\nHTTP {r.status_code}\n{esc(kind)}</code>{hint}"
        await out(editor(msg), result, [HOME], title="Key Check")
    elif wait in ("hours", "devices"):
        if not (text.isascii() and text.isdigit()):
            ctx.user_data["wait"] = wait
            return await out(send, "❌ Send numbers only.", [CANCEL])
        hours, limit = ctx.user_data.get("gen", (0, 0))
        ctx.user_data["gen"] = (int(text), limit) if wait == "hours" else (hours, int(text))
        await out(send, *gen_screen(ctx))
    else:
        await out(send, "👇 Choose with a button.", MENU)

# ---------- buttons ----------
async def click(u, ctx):
    q = u.callback_query
    if not is_owner(u):
        return await q.answer("Owner only", show_alert=True)
    await q.answer()
    cmd, *a = q.data.split(":")
    ctx.user_data.pop("wait", None)
    async def show(text, rows=()):
        await out(editor(q.message), text[:3500], [*rows, HOME])
    try:
        if cmd in ("stats", "keys", "key", "devs") or (cmd == "do" and "pending" in ctx.user_data):
            await processing(editor(q.message))
        if cmd == "menu":
            await out(editor(q.message), HELLO, MENU)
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
            try: await out(sender(ctx.bot, uid), f"💎 Your status: <b>{status}</b>")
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
            await show("✅ Backup sent.")
        elif cmd == "logs":
            rows = sql("SELECT ts,event FROM logs ORDER BY rowid DESC LIMIT 20")
            await show("\n".join(esc(f"{t} {e}") for t, e in rows) or "No activity yet.")
        elif cmd == "stats":
            stats = (await site.call("stats"))["stats"]
            await show("🏆 <b>API Stats</b>\n" + "\n".join(f"{esc(k)}: {esc(v)}" for k, v in stats.items()),
                       [[btn("🚀","Refresh","stats")]])
        elif cmd == "keys":
            page = int(a[0]); keys = (await site.call("keys"))["keys"]
            saved = dict(sql("SELECT key_id,key FROM keys"))
            lines, kb = [], []
            for k in keys[page*6:page*6+6]:
                kid, state = k["key_id"], k.get("effective_status")
                lines.append(f"🔑 {esc(kid)} · {esc(state)}\n" + (f"<code>{esc(saved[kid])}</code>" if kid in saved else "Key text not available"))
                kb.append([btn("🔑", f"{kid} · {state}", f"key:{kid}")])
            if len(keys) > page*6+6: kb.append([btn("➡️","Next",f"keys:{page+1}")])
            await show(f"💎 <b>All Keys: {len(keys)}</b>\n\n" + "\n\n".join(lines), kb)
        elif cmd == "key":
            kid = a[0]
            key = next((k for k in (await site.call("keys"))["keys"] if k["key_id"] == kid), None)
            if not key: return await show("❌ Key not found.")
            saved = sql("SELECT key FROM keys WHERE key_id=?", kid)
            top = f"🔑 <code>{esc(saved[0][0])}</code>" if saved else "🔑 Key text not available"
            body = "\n".join(f"{k.replace('_',' ').title()}: <code>{esc(v)}</code>" for k, v in key.items())
            copy = [[btn("💎","Copy Key",f"copy:{saved[0][0]}","success")]] if saved else []
            await show(f"{top}\n\n{body}", copy + [[btn("👀","Devices",f"devs:{kid}")],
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
            await out(editor(q.message), text, rows)
        elif cmd == "ask_text":
            ctx.user_data["wait"] = a[0]
            await out(editor(q.message), PROMPTS[a[0]], [CANCEL])
        elif cmd == "logout":
            site.csrf = site.http = None
            await show("✅ Logged out.")
        elif cmd == "send":
            message = ctx.user_data.pop("message", None)
            if not message: return await show("Nothing to send.")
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
            if not pending: return await show("Nothing to confirm.")
            action, payload = pending
            data = await site.call(action, payload)
            log(f"{action} {data.get('key_id', payload.get('key_id',''))}")
            if action == "generate":
                key, kid = data.get("key"), data.get("key_id")
                if not key: return await show("❌ The website sent no key. Check All Keys.")
                sql("INSERT OR REPLACE INTO keys VALUES(?,?)", kid, key)
                await show(f"✅ <b>Key Generated</b>\n\n🔑 <code>{esc(key)}</code>\n\nKey ID: <code>{esc(kid)}</code>\n"
                           f"Expiry hours: <code>{esc(data.get('expiry_hours'))}</code>\nDevice limit: <code>{esc(data.get('device_limit'))}</code>",
                           [[btn("💎","Copy Key",f"copy:{key}","success")], [btn("🔑","All Keys","keys:0")]])
            else:
                if action == "delete": sql("DELETE FROM keys WHERE key_id=?", payload["key_id"])
                await show(f"✅ {esc(data.get('message', 'Done.'))}")
    except ApiError as err:
        await show(f"❌ <b>Request Failed</b>\n<code>{esc(err)}</code>")
    except (KeyError, IndexError):
        await show("❌ Data is old or incomplete. Open it again from the menu.")

async def keep_alive(app):
    """Har 5 minute mein Telegram ko ek request."""
    while True:
        await asyncio.sleep(300)
        try: await app.bot.get_me()
        except Exception as err: logging.warning("keep-alive fail: %s", type(err).__name__)

async def on_start(app):
    app.bot_data["keep_alive"] = asyncio.create_task(keep_alive(app))

def main():
    if not BOT_TOKEN or not OWNER_ID: raise SystemExit("Set BOT_TOKEN and OWNER_ID in config.py")
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = Application.builder().token(BOT_TOKEN).post_init(on_start).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_input))
    app.add_handler(CallbackQueryHandler(click))
    app.run_polling()

if __name__ == "__main__":
    main()
