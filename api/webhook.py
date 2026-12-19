import os
import json
import asyncio
from http.server import BaseHTTPRequestHandler
import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, Update
from aiogram.filters import Command

BOT_TOKEN = os.environ["BOT_TOKEN"]
OCR_KEY = os.environ["OCR_SPACE_KEY"]
TMDB_KEY = os.environ.get("TMDB_API_KEY", "")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

ITEMS = []

CATEGORY_RU = {"movie": "🎬 Фильм", "series": "📺 Сериал", "anime": "🎌 Аниме"}

async def ocr_extract(image_url: str):
    async with aiohttp.ClientSession() as s:
        async with s.post(
            "https://api.ocr.space/parse/image",
            data={
                "url": image_url,
                "language": "rus",
                "isOverlayRequired": "false",
            },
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

def parse_ocr_text(text: str):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return "", ""
    title = lines[0][:100]
    desc = " ".join(lines[1:])[:500]
    return title, desc

async def save_and_reply(message: Message, title, category, description):
    ITEMS.append({"title": title, "category": category, "description": description})
    emoji = CATEGORY_RU.get(category, "•")
    await message.answer(
        f"Сохранено {emoji}\nНазвание: {title}\nОписание: {description[:300]}"
    )

@dp.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer("Кидай скриншот или текст. /list — список.")

@dp.message(Command("list"))
async def cmd_list(message: Message):
    if not ITEMS:
        await message.answer("Список пуст.")
        return
    grouped = {}
    for item in ITEMS:
        grouped.setdefault(item["category"], []).append(item)
    out = []
    for cat in ["movie", "series", "anime"]:
        if cat in grouped:
            out.append(f"\n{CATEGORY_RU[cat]}")
            for i, it in enumerate(grouped[cat], 1):
                out.append(f"{i}. {it['title']} — {it['description'][:120]}")
    await message.answer("\n".join(out))

@dp.message(F.photo)
async def handle_photo(message: Message):
    photo = message.photo[-1]
    file = await bot.get_file(photo.file_id)
    image_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file.file_path}"
    text = await ocr_extract(image_url)
    title, desc = parse_ocr_text(text)
    if not title:
        await message.answer("Не распознал. Напиши текстом.")
        return
    cat, tmdb_desc = await tmdb_lookup(title)
    if not cat:
        cat, tmdb_desc = await shikimori_lookup(title)
    if not cat:
        cat = "movie"
    await save_and_reply(message, title, cat, desc or tmdb_desc)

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
    await save_and_reply(message, title, cat, desc or tmdb_desc)

class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("content-length", 0))
        body = self.rfile.read(length)
        asyncio.run(self._process(body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    async def _process(self, body):
        data = json.loads(body)
        update = Update.model_validate(data, context={"bot": bot})
        await dp.feed_update(bot, update)
