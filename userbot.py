import ast, asyncio, io, json, operator, os, random, subprocess, tempfile, time
from collections import Counter
from urllib.parse import quote

import aiohttp, qrcode
from deep_translator import GoogleTranslator
from dotenv import load_dotenv
from PIL import Image, ImageFilter, ImageOps
from telethon import TelegramClient, events
from telethon.sessions import StringSession

load_dotenv()
API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
ADMIN_ID = int(os.environ["ADMIN_ID"])  # ваш числовой Telegram ID, см. README
SESSION = os.environ["SESSION"]  # строка сессии, полученная вами локально (см. README)

client = TelegramClient(StringSession(SESSION), API_ID, API_HASH)
NOTES = "notes.json"
tasks = set()
HANDLERS = {}


def cmd(*names):
    def wrap(f):
        for n in names:
            HANDLERS[n] = f
        return f
    return wrap


def spawn(coro):
    t = asyncio.create_task(coro)
    tasks.add(t)
    t.add_done_callback(tasks.discard)


def seconds(s):
    return int(s[:-1]) * {"с": 1, "м": 60, "ч": 3600}[s[-1]]


async def fetch(url):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
        async with s.get(url) as r:
            r.raise_for_status()
            return await r.text()


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.Mod: operator.mod}


def calc(n):
    if isinstance(n, ast.Constant) and type(n.value) in (int, float):
        return n.value
    if isinstance(n, ast.BinOp) and type(n.op) in OPS:
        return OPS[type(n.op)](calc(n.left), calc(n.right))
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
        return -calc(n.operand)
    raise ValueError("только + - * / %")


@cmd("помощь")
async def help_(e, arg):
    await e.edit("Команды (с точкой): " + ", ".join(sorted(HANDLERS)))


@cmd("пинг")
async def ping(e, arg):
    t = time.perf_counter()
    await e.edit("…")
    await e.edit(f"🏓 {(time.perf_counter() - t) * 1000:.0f} мс")


@cmd("кальк")
async def calc_(e, arg):
    await e.edit(f"{arg} = {calc(ast.parse(arg[:100], mode='eval').body)}")


@cmd("перевод", "tr")
async def translate(e, arg):
    lang, _, text = arg.partition(" ")
    r = await e.get_reply_message()
    tr = GoogleTranslator(source="auto", target=lang or "ru")
    await e.edit(await asyncio.to_thread(tr.translate, text or r.raw_text))


@cmd("курс")
async def rate(e, arg):
    p = arg.upper().split()
    amount = float(p[0]) if len(p) == 2 else 1
    coin = p[-1] if p else "TON"
    ids = {"TON": "the-open-network", "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana"}
    data = json.loads(await fetch(
        f"https://api.coingecko.com/api/v3/simple/price?ids={ids[coin]}&vs_currencies=usd"))
    await e.edit(f"{amount:g} {coin} = ${amount * data[ids[coin]]['usd']:,.2f}")


@cmd("погода")
async def weather(e, arg):
    await e.edit(await fetch(f"https://wttr.in/{quote(arg)}?format=3&lang=ru"))


@cmd("note")
async def note(e, arg):
    notes = {}
    if os.path.exists(NOTES):
        with open(NOTES, encoding="utf-8") as f:
            notes = json.load(f)
    p = arg.split(maxsplit=2)
    if len(p) == 3 and p[0] == "save":
        notes[p[1]] = p[2]
        with open(NOTES, "w", encoding="utf-8") as f:
            json.dump(notes, f, ensure_ascii=False)
        return await e.edit("✅ Сохранено")
    await e.edit(notes.get(arg, "Нет такой заметки"))


async def later(delay, chat, text):
    await asyncio.sleep(delay)
    await client.send_message(chat, text)


@cmd("напомни", "через")
async def delayed(e, arg):
    when, _, text = arg.partition(" ")
    remind = e.raw_text.startswith(".напомни")
    spawn(later(seconds(when), "me" if remind else e.chat_id, ("⏰ " if remind else "") + text))
    await e.delete()


@cmd("чатстат", "stat")
async def stat(e, arg):
    # Статистика по уже видимой переписке этого чата, без скрытого сбора данных.
    who, words, total = Counter(), Counter(), 0
    async for m in client.iter_messages(e.chat_id, limit=1000):
        total += 1
        who[getattr(m.sender, "first_name", None) or "?"] += 1
        if m.raw_text:
            words.update(w for w in m.raw_text.lower().split() if len(w) > 3)
    top = lambda c: ", ".join(f"{k} ({v})" for k, v in c.most_common(5))
    await e.edit(f"📊 Последние {total}\nАвторы: {top(who)}\nСлова: {top(words)}")


@cmd("del")
async def delete(e, arg):
    n = min(int(arg or 1), 100)
    ids = [m.id async for m in client.iter_messages(e.chat_id, from_user="me", limit=n + 1)]
    await client.delete_messages(e.chat_id, ids)


@cmd("печатает", "записывает")
async def typing(e, arg):
    kind = "typing" if e.raw_text.startswith(".печатает") else "record-audio"
    await e.delete()
    async with client.action(e.chat_id, kind):
        await asyncio.sleep(min(int(arg or 30), 300))


async def animate(e, frames):
    for f in frames:
        await e.edit(f)
        await asyncio.sleep(0.8)


@cmd("type")
async def type_(e, arg):
    s = arg[:60]
    await animate(e, [s[:i] + "▌" for i in range(3, len(s) + 3, 3)] + [s])


@cmd("загрузка")
async def loading(e, arg):
    await animate(e, ["▓" * i + "░" * (10 - i) for i in range(0, 11, 2)] + [arg or "Готово!"])


@cmd("бомба")
async def bomb(e, arg):
    await animate(e, ["💣 3", "💣 2", "💣 1", "💥", arg or "Бум!"])


@cmd("матрица")
async def matrix(e, arg):
    noise = ["".join(random.choice("01ﾊﾐﾋｰ") for _ in range(20)) for _ in range(5)]
    await animate(e, noise + [arg or "Wake up"])


@cmd("слот")
async def slot(e, arg):
    await e.edit(" | ".join(random.choice("🍒🍋💎7") for _ in range(3)))


@cmd("спойлер")
async def spoiler(e, arg):
    await e.edit(f"||{arg}||")


@cmd("sw")
async def layout(e, arg):
    en, ru = "qwertyuiop[]asdfghjkl;'zxcvbnm,.", "йцукенгшщзхъфывапролджэячсмитьбю"
    r = await e.get_reply_message()
    await e.edit((arg or r.raw_text).lower().translate(str.maketrans(en, ru)))


@cmd("время")
async def now(e, arg):
    await e.edit(time.strftime("%H:%M:%S %d.%m.%Y"))


@cmd("инфо")
async def info(e, arg):
    r = await e.get_reply_message()
    u = await (r.get_sender() if r else e.get_chat())
    await e.edit(f"👤 {getattr(u, 'first_name', '')} {getattr(u, 'last_name', '') or ''}\n"
                 f"ID: {u.id}\nUsername: @{getattr(u, 'username', None) or '—'}")


@cmd("dox")
async def dox(e, arg):
    r = await e.get_reply_message()
    user = await (r.get_sender() if r else e.get_chat())
    name = arg or getattr(user, "first_name", None) or "Аноним"
    p = random.choice
    await e.edit("\n".join([
        f"🕵️ ДОСЬЕ (всё выдумано): {name}",
        "📍 " + p(["Под одеялом", "У холодильника", "В очереди за шаурмой"]),
        "💼 " + p(["Дегустатор пельменей", "Министр прокрастинации", "Укротитель Wi-Fi"]),
        "💰 " + p(["3 крышки и чек", "17 гривен в старой куртке", "NFT кота"]),
        "😱 Боится: " + p(["голосовых на 7 минут", "зарядки 1%", "звонков без предупреждения"]),
        f"⚠️ Опасность для печенья: {random.randint(1, 100)}%",
    ]))


async def source(e):
    r = await e.get_reply_message()
    if not r or not r.media:
        raise ValueError("ответь на медиа")
    if r.noforwards or r.chat.noforwards or getattr(r.media, "ttl_seconds", None):
        raise ValueError("защищённое или исчезающее медиа не копирую")
    return r


@cmd("qr")
async def qr(e, arg):
    out = io.BytesIO()
    qrcode.make(arg).save(out, "PNG")
    out.name, _ = "qr.png", out.seek(0)
    await e.respond(file=out)


@cmd("чб", "инверт", "блюр", "зеркало", "шакал", "стикер")
async def picture(e, arg):
    r = await source(e)
    img = Image.open(io.BytesIO(await r.download_media(bytes))).convert("RGB")
    name = e.raw_text.split()[0][1:].lower()
    if name == "чб":
        img = ImageOps.grayscale(img)
    elif name == "инверт":
        img = ImageOps.invert(img)
    elif name == "блюр":
        img = img.filter(ImageFilter.GaussianBlur(6))
    elif name == "зеркало":
        img = ImageOps.mirror(img)
    elif name == "шакал":
        w, h = img.size
        img = img.resize((max(1, w // 4), max(1, h // 4))).resize((w, h))
    else:
        img.thumbnail((512, 512))
    out = io.BytesIO()
    img.save(out, "WEBP" if name == "стикер" else "JPEG", quality=5 if name == "шакал" else 90)
    out.name = "s.webp" if name == "стикер" else "p.jpg"
    out.seek(0)
    await e.respond(file=out)


FILTERS = {
    "mp3": None,
    "ускор": "atempo=1.5",
    "замедл": "atempo=0.7",
    "реверс": "areverse",
    "бурундук": "asetrate=48000*1.5,aresample=48000",
    "демон": "asetrate=48000*0.7,aresample=48000",
    "басс": "bass=g=15",
}


@cmd(*FILTERS)
async def audio(e, arg):
    r = await source(e)
    f = FILTERS[e.raw_text.split()[0][1:].lower()]
    with tempfile.TemporaryDirectory() as d:
        src = await r.download_media(os.path.join(d, "in"))
        out = os.path.join(d, "out.mp3")
        flt = ["-af", "aresample=48000," + f] if f else []
        await asyncio.to_thread(subprocess.run, ["ffmpeg", "-i", src, "-vn", *flt, out],
                                check=True, capture_output=True)
        await e.respond(file=out)


@client.on(events.NewMessage(outgoing=True, pattern=r"^\.\S+"))
async def dispatch(e):
    # Доп. проверка: команды выполняются только если это аккаунт ADMIN_ID.
    if e.sender_id != ADMIN_ID:
        return
    head, *rest = e.raw_text.split(maxsplit=1)
    handler = HANDLERS.get(head[1:].lower())
    if handler:
        try:
            await handler(e, rest[0] if rest else "")
        except Exception as err:
            await client.send_message("me", f"Ошибка {head}: {err}")


async def main():
    me = await client.get_me()
    if me.id != ADMIN_ID:
        print("ADMIN_ID не совпадает с вошедшим аккаунтом — выхожу.")
        await client.disconnect()
        return
    print("Юзербот запущен")
    await client.run_until_disconnected()


if __name__ == "__main__":
    with client:
        client.loop.run_until_complete(main())
