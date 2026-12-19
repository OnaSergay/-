import os
import json
import aiohttp
from aiohttp import web

BOT_TOKEN = os.environ["BOT_TOKEN"]
OCR_KEY = os.environ["OCR_SPACE_KEY"]
TMDB_KEY = os.environ.get("TMDB_API_KEY", "")

ITEMS = []

async def send_message(chat_id, text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    async with aiohttp.ClientSession() as s:
        await s.post(url, json={"chat_id": chat_id, "text": text})

async def ocr_extract(image_url):
    async with aiohttp.ClientSession() as s:
        async with s.post(
            "https://api.ocr.space/parse/image",
            data={"url": image_url, "language": "rus"},
            headers={"apikey": OCR_KEY},
        ) as r:
            data = await r.json()
    try:
        return data["ParsedResults"][0]["ParsedText"].strip()
    except Exception:
        return ""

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

async def shikimori_lookup(title):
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

async def handler(request):
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": True})

    message = body.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    text = message.get("text", "")
    photo = message.get("photo")

    if not chat_id:
        return web.json_response({"ok": True})

    if text == "/start":
        await send_message(chat_id, "Кидай скриншот или текст. /list — список.")
    elif text == "/list":
        if not ITEMS:
            await send_message(chat_id, "Список пуст.")
        else:
            out = []
            for cat, emoji in [("movie", "🎬 Фильм"), ("series", "📺 Сериал"), ("anime", "🎌 Аниме")]:
                cat_items = [it for it in ITEMS if it["category"] == cat]
                if cat_items:
                    out.append(f"\n{emoji}")
                    for i, it in enumerate(cat_items, 1):
                        out.append(f"{i}. {it['title']} — {it['description'][:120]}")
            await send_message(chat_id, "\n".join(out))
    elif photo:
        file_id = photo[-1]["file_id"]
        file_info_url = f"https://api.telegram.org/bot{BOT_TOKEN}/getFile"
        async with aiohttp.ClientSession() as s:
            async with s.get(file_info_url, params={"file_id": file_id}) as r:
                data = await r.json()
        file_path = data.get("result", {}).get("file_path", "")
        image_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"
        ocr_text = await ocr_extract(image_url)
        lines = [l.strip() for l in ocr_text.splitlines() if l.strip()]
        title = lines[0][:100] if lines else ""
        desc = " ".join(lines[1:])[:500] if len(lines) > 1 else ""
        if not title:
            await send_message(chat_id, "Не распознал. Напиши текстом.")
        else:
            cat, tmdb_desc = await tmdb_lookup(title)
            if not cat:
                cat, tmdb_desc = await shikimori_lookup(title)
            if not cat:
                cat = "movie"
            final_desc = desc or tmdb_desc
            ITEMS.append({"title": title, "category": cat, "description": final_desc})
            emoji = {"movie": "🎬 Фильм", "series": "📺 Сериал", "anime": "🎌 Аниме"}.get(cat, "•")
            await send_message(chat_id, f"Сохранено {emoji}\n{title}\n{final_desc[:300]}")
    else:
        # текстовое сообщение
        if " — " in text:
            title, desc = text.split(" — ", 1)
        elif " - " in text:
            title, desc = text.split(" - ", 1)
        else:
            title, desc = text, ""
        title, desc = title.strip(), desc.strip()
        cat, tmdb_desc = await tmdb_lookup(title)
        if not cat:
            cat, tmdb_desc = await shikimori_lookup(title)
        if not cat:
            cat = "movie"
        final_desc = desc or tmdb_desc
        ITEMS.append({"title": title, "category": cat, "description": final_desc})
        emoji = {"movie": "🎬 Фильм", "series": "📺 Сериал", "anime": "🎌 Аниме"}.get(cat, "•")
        await send_message(chat_id, f"Сохранено {emoji}\n{title}\n{final_desc[:300]}")

    return web.json_response({"ok": True})

app = web.Application()
app.router.add_post("/api/webhook.py", handler)
