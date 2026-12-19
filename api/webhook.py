import os
import re
import aiohttp
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

BOT_TOKEN = os.environ["BOT_TOKEN"]
OCR_KEY = os.environ["OCR_SPACE_KEY"]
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

def extract_title(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]

    for line in lines:
        m = re.search(r'[«"“]([^«»"”]{2,60})[»"”]', line)
        if m:
            cand = m.group(1).strip()
            if len(re.findall(r'[A-Za-zА-Яа-яЁё]', cand)) >= 2:
                return cand

    for line in lines:
        m = re.search(r'(?:к/ф|фильм|сериал|аниме)\s+([A-Za-zА-Яа-яЁё0-9\s\-:]{2,60})', line, re.I)
        if m:
            return m.group(1).strip()

    bad_words = [
        "подписк", "рекоменд", "главная", "друзья", "профиль", "тыс",
        "лайк", "коммент", "поиск", "мотрет", "кино под винцо",
        "кидай скриншот", "список", "очистить", "помощь", "как добавить",
        "lte", "wi-fi", "батарея", "сообщение", "сегодня", "входящие"
    ]
    for line in lines:
        low = line.lower()
        if any(w in low for w in bad_words):
            continue
        if len(line) > 60:
            continue
        if line.startswith("#") or line.startswith("@"):
            continue
        if re.fullmatch(r"[\d\s:.,/+\-•|IlLTE]+", line):
            continue
        if len(re.findall(r'[A-Za-zА-Яа-яЁё]', line)) < 3:
            continue
        return line[:100]

    return ""

async def shikimori_lookup(title):
    if len(title) < 3:
        return None, None
    url = "https://shikimori.one/api/animes"
    params = {"search": title, "limit": 1}
    headers = {"User-Agent": "MovieBot/1.0"}
    async with aiohttp.ClientSession() as s:
        async with s.get(url, params=params, headers=headers) as r:
            if r.status != 200:
                return None, None
            data = await r.json()
    if data:
        desc = re.sub(r"<[^>]+>", "", data[0].get("description") or "")
        return "anime", desc.strip()
    return None, None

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
        await send_message(
            chat_id,
            "Привет! Я сохраняю фильмы, сериалы и аниме.\n\n"
            "📸 Отправь скриншот или напиши текстом:\nНачало — сон во сне\n\n"
            "Или пользуйся кнопками ниже 👇",
            reply_markup=MENU
        )
    elif text == "/list" or text == "📋 Список":
        await send_message(chat_id, format_list())
    elif text == "➕ Как добавить":
        await send_message(
            chat_id,
            "📸 Отправь скриншот фильма/аниме — я распознаю название.\n"
            "✍️ Или напиши текстом: Название — описание (описание необязательно)."
        )
    elif text == "🗑 Очистить":
        ITEMS.clear()
        await send_message(chat_id, "Список очищен.")
    elif text == "ℹ️ Помощь":
        await send_message(
            chat_id,
            "Команды:\n/start — меню\n/list — показать список\n"
            "Кнопка 🗑 Очистить — удалить всё."
        )
    elif photo:
        file_id = photo[-1]["file_id"]
        file_info_url = f"https://api.telegram.org/bot{BOT_TOKEN}/getFile"
        async with aiohttp.ClientSession() as s:
            async with s.get(file_info_url, params={"file_id": file_id}) as r:
                data = await r.json()
        file_path = data.get("result", {}).get("file_path", "")
        image_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"
        ocr_text = await ocr_extract(image_url)
        title = extract_title(ocr_text)
        if not title:
            await send_message(
                chat_id,
                "😔 Не смог распознать название.\nВведи вручную: Название — описание (или просто название)."
            )
            return JSONResponse({"ok": True})
        cat, api_desc = await shikimori_lookup(title)
        if not cat:
            cat, api_desc = await tmdb_lookup(title)
        if not cat:
            cat = "movie"
        final_desc = api_desc or ""
        note = ""
        if not final_desc:
            final_desc = ocr_text.replace("\n", " ")[:300]
            note = "\n\n⚠️ Описание не найдено в базе, сохранил текст со скриншота."
        ITEMS.append({"title": title, "category": cat, "description": final_desc})
        emoji = {"movie": "🎬 Фильм", "series": "📺 Сериал", "anime": "🎌 Аниме"}.get(cat, "•")
        await send_message(chat_id, f"Сохранено {emoji}\n{title}\n{final_desc[:300]}{note}")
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
        cat, api_desc = await shikimori_lookup(title)
        if not cat:
            cat, api_desc = await tmdb_lookup(title)
        if not cat:
            cat = "movie"
        final_desc = desc or api_desc
        note = ""
        if not final_desc:
            note = "\n\n⚠️ Описание не найдено. Можешь добавить вручную: Название — описание"
        ITEMS.append({"title": title, "category": cat, "description": final_desc or "—"})
        emoji = {"movie": "🎬 Фильм", "series": "📺 Сериал", "anime": "🎌 Аниме"}.get(cat, "•")
        await send_message(chat_id, f"Сохранено {emoji}\n{title}\n{final_desc[:300]}{note}")

    return JSONResponse({"ok": True})
