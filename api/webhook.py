import os
import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, Update
from aiogram.filters import Command
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

BOT_TOKEN = os.environ["BOT_TOKEN"]
OCR_KEY = os.environ["OCR_SPACE_KEY"]
TMDB_KEY = os.environ.get("TMDB_API_KEY", "")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

ITEMS = []
CATEGORY_RU = {"movie": "🎬 Фильм", "series": "📺 Сериал", "anime": "🎌 Аниме"}

@dp.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer("Кидай скриншот или текст. /list — список.")

@dp.message(Command("list"))
async def cmd_list(message: Message):
    if not ITEMS:
        await message.answer("Список пуст.")
        return
    out = []
    for cat, emoji in CATEGORY_RU.items():
        cat_items = [it for it in ITEMS if it["category"] == cat]
        if cat_items:
            out.append(f"\n{emoji}")
            for i, it in enumerate(cat_items, 1):
                out.append(f"{i}. {it['title']} — {it['description'][:120]}")
    await message.answer("\n".join(out))

async def ocr_extract(image_url: str):
    async with aiohttp.ClientSession() as s:
        async with s.post(
            "https://api.ocr.space/parse/image",
            data={"url": image_url, "language": "rus", "isOverlayRequired": "false"},
            headers={"apikey": OCR_KEY},
        ) as r:
            data = await r.json()
    return data["ParsedResults"][0]["ParsedText"].strip()

async def tmdb_lookup(title: str):
    for cat, endpoint in [("movie", "movie"), ("series", "tv")]:
        url = f"https://api.themoviedb.org/3/search/{endpoint}"
        params = {"api_key": TMDB_KEY, "query": title, "language": "ru-RU"}
        async with aiohttp.ClientSession() as s:
            async with s.get(url, params=params) as r:
                if r.status != 200:
                    continue
                data = await r.json()
        results = data.get("results", [])
        if results:
            return cat, results[0].get("overview") or ""
    return None, None

async def shikimori_lookup(title: str):
    url = "https://shikimori.one/api/animes"
    params = {"search": title, "limit": 1}
    headers = {"User-Agent": "MovieBot/1.0"}
    async with aiohttp.ClientSession() as s:
        async with s.get(url, params=params, headers=headers) as r:
            if r.status != 200:
                return None, None
            data = await r.json()
    if data:
        return "anime", data[0].get("description") or ""
    return None, None

@dp.message(F.photo)
async def handle_photo(message: Message):
    photo = message.photo[-1]
    file = await bot.get_file(photo.file_id)
    image_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file.file_path}"
    text = await ocr_extract(image_url)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    title = lines[0][:100] if lines else ""
    desc = " ".join(lines[1:])[:500] if len(lines) > 1 else ""
    if not title:
        await message.answer("Не распознал. Напиши текстом.")
        return
    cat, tmdb_desc = await tmdb_lookup(title)
    if not cat:
        cat, tmdb_desc = await shikimori_lookup(title)
    if not cat:
        cat = "movie"
    final_desc = desc or tmdb_desc
    ITEMS.append({"title": title, "category": cat, "description": final_desc})
    await message.answer(f"Сохранено {CATEGORY_RU.get(cat, '•')}\n{title}\n{final_desc[:300]}")

@dp.message(F.text & ~F.text.startswith("/"))
async def handle_text(message: Message):
    raw = message.text.strip()
    if " — " in raw:
        title, desc = raw.split(" — ", 1)
    elif " - " in raw:
        title, desc = raw.split(" - ", 1)
    else:
        title, desc = raw, ""
    title, desc = title.strip(), desc.strip()
    cat, tmdb_desc = await tmdb_lookup(title)
    if not cat:
        cat, tmdb_desc = await shikimori_lookup(title)
    if not cat:
        cat = "movie"
    final_desc = desc or tmdb_desc
    ITEMS.append({"title": title, "category": cat, "description": final_desc})
    await message.answer(f"Сохранено {CATEGORY_RU.get(cat, '•')}\n{title}\n{final_desc[:300]}")

app = web.Application()
SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path="/api/webhook.py")
setup_application(app, dp, bot=bot)
