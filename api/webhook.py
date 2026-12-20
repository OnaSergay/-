import os
import json
import base64
import aiohttp
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_KEY = os.environ["GEMINI_KEY"]
TMDB_KEY = os.environ.get("TMDB_API_KEY", "")

app = FastAPI()
ITEMS = []

MENU = {
    "keyboard": [
        [{"text": "📋 Список"}, {"text": "➕ Как добавить"}],
        [{"text": "🗑 Очистить"}, {"text": "ℹ️ Помощь"}]
    ],
    "resize_keyboard": True,
    "is_persistent": True
}

async def send_message(chat_id, text, reply_markup=None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    async with aiohttp.ClientSession() as s:
        await s.post(url, json=payload)

async def gemini_analyze(image_bytes):
    b64 = base64.b64encode(image_bytes).decode()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={GEMINI_KEY}"
    payload = {
        "contents": [{
            "parts": [
                {"text": (
                    "Это скриншот с информацией о фильме, сериале или аниме. "
                    "Определи точное название и категорию (movie / series / anime). "
                    "Верни строго JSON без пояснений и без markdown: "
                    '{"title":"...","category":"movie|series|anime","description":"..."}'
                )},
                {"inline_data": {"mime_type": "image/jpeg", "data": b64}}
            ]
        }]
    }
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=payload) as r:
            data = await r.json()
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        return json.loads(text)
    except Exception:
        return None

async def tmdb_lookup(title):
    for cat, ep in [("movie", "movie"), ("series", "tv")]:
        url = f"https://api.themoviedb.org/3/search/{ep}"
        params = {"api_key": TMDB_KEY, "query": title, "language": "ru-RU"}
        async with aiohttp.ClientSession() as s:
            async with s.get(url, params=params) as r:
                if r.status != 200:
                    continue
                data = await r.json()
        res = data.get("results", [])
        if res:
            return cat, res[0].get("overview") or ""
    return None, None

def format_list():
    if not ITEMS:
        return "Список пуст."
    out = []
    for cat, emoji in [("movie", "🎬 Фильм"), ("series", "📺 Сериал"), ("anime", "🎌 Аниме")]:
        cat_items = [it for it in ITEMS if it["category"] == cat]
        if cat_items:
            out.append(f"\n{emoji}")
            for i, it in enumerate(cat_items, 1):
                out.append(f"{i}. {it['title']} — {it['description'][:120]}")
    return "\n".join(out) if out else "Список пуст."

@app.post("/api/webhook.py")
async def handler(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": True})

    message = body.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    text = message.get("text", "")
    photo = message.get("photo")

    if not chat_id:
        return JSONResponse({"ok": True})

    if text == "/start":
        await send_message(chat_id, "Привет! Я сохраняю фильмы, сериалы и аниме.\n\n📸 Отправь скриншот или напиши текстом:\nНачало — сон во сне\n\nИли пользуйся кнопками ниже 👇", reply_markup=MENU)
    elif text == "/list" or text == "📋 Список":
        await send_message(chat_id, format_list())
    elif text == "➕ Как добавить":
        await send_message(chat_id, "📸 Отправь скриншот фильма/аниме — я распознаю название.\n✍️ Или напиши текстом: Название — описание.")
    elif text == "🗑 Очистить":
        ITEMS.clear()
        await send_message(chat_id, "Список очищен.")
    elif text == "ℹ️ Помощь":
        await send_message(chat_id, "Команды:\n/start — меню\n/list — список\n🗑 Очистить — удалить всё.")
    elif photo:
        file_id = photo[-1]["file_id"]
        async with aiohttp.ClientSession() as s:
            async with s.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getFile", params={"file_id": file_id}) as r:
                data = await r.json()
        file_path = data.get("result", {}).get("file_path", "")
        image_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"
        async with aiohttp.ClientSession() as s:
            async with s.get(image_url) as r:
                image_bytes = await r.read()

        result = await gemini_analyze(image_bytes)
        if not result or not result.get("title"):
            await send_message(chat_id, "😔 Не смог распознать. Напиши текстом: Название — описание")
            return JSONResponse({"ok": True})

        title = result["title"].strip()
        cat = result.get("category", "movie")
        desc = result.get("description", "").strip()
        if not desc and cat in ("movie", "series"):
            _, api_desc = await tmdb_lookup(title)
            if api_desc:
                desc = api_desc
        ITEMS.append({"title": title, "category": cat, "description": desc or "—"})
        emoji = {"movie": "🎬 Фильм", "series": "📺 Сериал", "anime": "🎌 Аниме"}.get(cat, "•")
        await send_message(chat_id, f"Сохранено {emoji}\n{title}\n{desc[:300]}")
    else:
        if " — " in text:
            title, desc = text.split(" — ", 1)
        elif " - " in text:
            title, desc = text.split(" - ", 1)
        else:
            title, desc = text, ""
        title, desc = title.strip(), desc.strip()
        if not title:
            return JSONResponse({"ok": True})
        cat, api_desc = await tmdb_lookup(title)
        cat = cat or "movie"
        final_desc = desc or api_desc
        ITEMS.append({"title": title, "category": cat, "description": final_desc or "—"})
        emoji = {"movie": "🎬 Фильм", "series": "📺 Сериал", "anime": "🎌 Аниме"}.get(cat, "•")
        await send_message(chat_id, f"Сохранено {emoji}\n{title}\n{final_desc[:300]}")

    return JSONResponse({"ok": True})
