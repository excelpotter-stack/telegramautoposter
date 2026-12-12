import argparse
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import requests
from deep_translator import GoogleTranslator

STATE_FILE = Path("state.json")
QUOTES_FILE = Path("quotes.json")

THE_HINDU_NATIONAL_RSS = "https://www.thehindu.com/news/national/feeder/default.rss"
PIB_HINDI_RSS = "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=2&Regid=3"

YOJANA_NEWS_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus('"नई योजना" OR "सरकारी योजना" OR "केंद्र सरकार योजना" OR "पीएम योजना" when:3d')
    + "&hl=hi&gl=IN&ceid=IN:hi"
)
RAJASTHAN_NEWS_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus("राजस्थान सरकार OR राजस्थान योजना OR राजस्थान बजट OR RPSC OR RAS when:2d")
    + "&hl=hi&gl=IN&ceid=IN:hi"
)
RBSE_NEWS_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus('RBSE OR "राजस्थान बोर्ड" OR "माध्यमिक शिक्षा बोर्ड अजमेर" when:3d')
    + "&hl=hi&gl=IN&ceid=IN:hi"
)

YOJANA_KEYWORDS = [
    "योजना", "मिशन", "अभियान", "पोर्टल", "सब्सिडी", "छात्रवृत्ति",
    "किसान", "आवास", "कौशल", "रोजगार", "पेंशन", "स्वास्थ्य", "मंत्रिमंडल",
]

REQUEST_TIMEOUT = 20
HEADERS = {"User-Agent": "TelegramAutoPoster/1.0"}
IST = timezone(timedelta(hours=5, minutes=30))

HINDI_MONTHS = {
    1: "जनवरी", 2: "फरवरी", 3: "मार्च", 4: "अप्रैल",
    5: "मई", 6: "जून", 7: "जुलाई", 8: "अगस्त",
    9: "सितंबर", 10: "अक्टूबर", 11: "नवंबर", 12: "दिसंबर",
}

BRAND_FOOTER = (
    "━━━━━━━━━━━━━━━━━━━━\n"
    "📚 <b>PARIDHI LIVE</b> — <i>सपनों से सफलता तक</i>\n"
    "📝 फ्री नोट्स, डेली क्विज़ और परीक्षा-आधारित टेस्ट सीरीज़ के लिए:\n"
    "📲 <b>App:</b> Download from Play Store (PARIDHI LIVE)\n"
    "▶️ <b>YouTube:</b> <a href=\"https://www.youtube.com/@ParidhiLive\">Subscribe PARIDHI LIVE</a>\n"
    "👉 <b>Join Telegram:</b> @Joinparidhi"
)


def ist_date_str() -> str:
    now = datetime.now(IST)
    return f"{now.day} {HINDI_MONTHS[now.month]} {now.year}"


def build_footer(hashtags: str) -> str:
    return f"{BRAND_FOOTER}\n{hashtags}"


def translate_to_hindi(text: str) -> str:
    if not text:
        return ""
    try:
        translated = GoogleTranslator(source="en", target="hi").translate(text[:4500])
        return (translated or text).strip()
    except Exception as exc:
        print(f"Warning: translation failed, using original text: {exc}", file=sys.stderr)
        return text


def clean_html_text(raw: str, max_len: int = 240) -> str:
    text = html.unescape(raw or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        cut = text[:max_len].rsplit(" ", 1)[0]
        text = cut.rstrip(".,;:") + "..."
    return text


def load_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        with STATE_FILE.open("r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "posted_hindu_links": [],
        "posted_yojana_links": [],
        "posted_raj_links": [],
        "posted_rbse_links": [],
        "quote_index": 0,
    }


def save_state(state: dict[str, Any]) -> None:
    for key in ("posted_hindu_links", "posted_yojana_links", "posted_raj_links", "posted_rbse_links"):
        state[key] = state.get(key, [])[-150:]
    with STATE_FILE.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def send_telegram_message(bot_token: str, chat_id: str, text: str, disable_preview: bool = True) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": disable_preview,
    }
    resp = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT)
    if not resp.ok:
        raise RuntimeError(f"Telegram API error {resp.status_code}: {resp.text}")


def fetch_rss_items(url: str, limit: int = 20, summary_len: int = 240) -> list[dict[str, str]]:
    resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)

    items: list[dict[str, str]] = []
    for item in root.findall(".//item")[:limit]:
        title = clean_html_text(item.findtext("title") or "", max_len=200)
        link = (item.findtext("link") or "").strip()
        summary = clean_html_text(item.findtext("description") or "", max_len=summary_len)
        if title and link:
            items.append({"title": title, "link": link, "summary": summary})
    return items


def post_the_hindu(bot_token: str, chat_id: str, state: dict[str, Any]) -> bool:
    posted = set(state.get("posted_hindu_links", []))
    new_items: list[dict[str, str]] = []

    try:
        for item in fetch_rss_items(THE_HINDU_NATIONAL_RSS, limit=15, summary_len=240):
            if item["link"] not in posted:
                new_items.append(item)
                posted.add(item["link"])
            if len(new_items) >= 5:
                break
    except Exception as exc:
        print(f"Warning: failed to fetch The Hindu RSS: {exc}", file=sys.stderr)
        return False

    if not new_items:
        print("No new The Hindu items found.")
        return False

    lines = [
        f"📰 <b>द हिंदू परीक्षा अपडेट (हिंदी में) | {ist_date_str()}</b>",
        "<i>(UPSC / RAS / SSC / Banking के लिए मुख्य राष्ट्रीय समाचार एवं तथ्य)</i>\n",
    ]
    for idx, item in enumerate(new_items, start=1):
        hi_title = html.escape(translate_to_hindi(item["title"]))
        safe_link = html.escape(item["link"], quote=True)
        block = f"<b>{idx}.</b> <a href=\"{safe_link}\">{hi_title}</a>\n"
        if item["summary"] and item["summary"].lower() != item["title"].lower():
            hi_summary = html.escape(translate_to_hindi(item["summary"]))
            block += f"🔹 <b>मुख्य तथ्य:</b> {hi_summary}\n"
        lines.append(block)

    lines.append(build_footer("#TheHindu #CurrentAffairs #HindiGK #ExamPrep #ParidhiLive"))
    send_telegram_message(bot_token, chat_id, "\n".join(lines), disable_preview=True)

    state.setdefault("posted_hindu_links", []).extend(item["link"] for item in new_items)
    print(f"Posted {len(new_items)} The Hindu items in Hindi.")
    return True


def post_govt_yojana(bot_token: str, chat_id: str, state: dict[str, Any]) -> bool:
    posted = set(state.get("posted_yojana_links", []))
    new_items: list[dict[str, Any]] = []

    try:
        for item in fetch_rss_items(PIB_HINDI_RSS, limit=25, summary_len=320):
            if item["link"] in posted:
                continue
            combined = f"{item['title']} {item['summary']}"
            if any(kw in combined for kw in YOJANA_KEYWORDS):
                new_items.append({**item, "source": "PIB हिंदी", "has_summary": True})
                posted.add(item["link"])
            if len(new_items) >= 3:
                break
    except Exception as exc:
        print(f"Warning: failed to fetch PIB Yojana items: {exc}", file=sys.stderr)

    if len(new_items) < 5:
        try:
            for item in fetch_rss_items(YOJANA_NEWS_RSS, limit=10, summary_len=240):
                if item["link"] not in posted:
                    new_items.append({**item, "source": "सरकारी योजना समाचार", "has_summary": False})
                    posted.add(item["link"])
                if len(new_items) >= 5:
                    break
        except Exception as exc:
            print(f"Warning: failed to fetch Yojana news: {exc}", file=sys.stderr)

    if not new_items:
        print("No new Govt Yojana items found.")
        return False

    lines = [
        f"🏛️ <b>सरकारी नई योजना अपडेट (Govt Yojana) | {ist_date_str()}</b>",
        "<i>(योजना का नाम, मुख्य उद्देश्य, लाभ एवं परीक्षा उपयोगी तथ्य)</i>\n",
    ]
    for idx, item in enumerate(new_items, start=1):
        safe_title = html.escape(item["title"])
        safe_link = html.escape(item["link"], quote=True)
        block = f"<b>{idx}. योजना / पहल:</b> <a href=\"{safe_link}\">{safe_title}</a>\n"
        if item["has_summary"] and item["summary"] and item["summary"].lower() != item["title"].lower():
            block += f"🔹 <b>मुख्य विवरण व लाभ:</b> {html.escape(item['summary'])}\n"
        block += f"📌 <i>स्रोत: {html.escape(item['source'])}</i>\n"
        lines.append(block)

    lines.append(build_footer("#GovtSchemes #SarkariYojana #CurrentAffairs #ParidhiLive"))
    send_telegram_message(bot_token, chat_id, "\n".join(lines), disable_preview=True)

    state.setdefault("posted_yojana_links", []).extend(item["link"] for item in new_items)
    print(f"Posted {len(new_items)} Govt Yojana items.")
    return True


def post_rajasthan_ca(bot_token: str, chat_id: str, state: dict[str, Any]) -> bool:
    posted = set(state.get("posted_raj_links", []))
    new_items: list[dict[str, str]] = []

    try:
        for item in fetch_rss_items(RAJASTHAN_NEWS_RSS, limit=12):
            if item["link"] not in posted:
                new_items.append(item)
                posted.add(item["link"])
            if len(new_items) >= 5:
                break
    except Exception as exc:
        print(f"Warning: failed to fetch Rajasthan news: {exc}", file=sys.stderr)
        return False

    if not new_items:
        print("No new Rajasthan current affairs items found.")
        return False

    lines = [
        f"🐪 <b>राजस्थान विशेष करेंट अफेयर्स | {ist_date_str()}</b>",
        "<i>(RAS, CET, REET, Patwar व राजस्थान की सभी परीक्षाओं हेतु)</i>\n",
    ]
    for idx, item in enumerate(new_items, start=1):
        safe_title = html.escape(item["title"])
        safe_link = html.escape(item["link"], quote=True)
        lines.append(f"<b>{idx}.</b> <a href=\"{safe_link}\">{safe_title}</a>")

    lines.append("\n" + build_footer("#RajasthanGK #RAS #CET #RajasthanCurrentAffairs #ParidhiLive"))
    send_telegram_message(bot_token, chat_id, "\n".join(lines), disable_preview=True)

    state.setdefault("posted_raj_links", []).extend(item["link"] for item in new_items)
    print(f"Posted {len(new_items)} Rajasthan items.")
    return True


def post_rbse_updates(bot_token: str, chat_id: str, state: dict[str, Any]) -> bool:
    posted = set(state.get("posted_rbse_links", []))
    new_items: list[dict[str, str]] = []

    try:
        for item in fetch_rss_items(RBSE_NEWS_RSS, limit=10):
            if item["link"] not in posted:
                new_items.append(item)
                posted.add(item["link"])
            if len(new_items) >= 4:
                break
    except Exception as exc:
        print(f"Warning: failed to fetch RBSE updates: {exc}", file=sys.stderr)
        return False

    if not new_items:
        print("No new RBSE board updates found.")
        return False

    lines = [
        f"📢 <b>RBSE बोर्ड परीक्षा अपडेट (Class 10 &amp; 12) | {ist_date_str()}</b>",
        "<i>(राजस्थान माध्यमिक शिक्षा बोर्ड, अजमेर — ताज़ा सूचनाएं)</i>\n",
    ]
    for idx, item in enumerate(new_items, start=1):
        safe_title = html.escape(item["title"])
        safe_link = html.escape(item["link"], quote=True)
        lines.append(f"<b>{idx}.</b> <a href=\"{safe_link}\">{safe_title}</a>")

    lines.append("\n" + build_footer("#RBSE #RajasthanBoard #Class10 #Class12 #ParidhiLive"))
    send_telegram_message(bot_token, chat_id, "\n".join(lines), disable_preview=True)

    state.setdefault("posted_rbse_links", []).extend(item["link"] for item in new_items)
    print(f"Posted {len(new_items)} RBSE updates.")
    return True


def post_motivational_quote(bot_token: str, chat_id: str, state: dict[str, Any]) -> bool:
    if not QUOTES_FILE.exists():
        raise FileNotFoundError(f"Missing {QUOTES_FILE}")

    with QUOTES_FILE.open("r", encoding="utf-8") as f:
        quotes = json.load(f)

    if not quotes:
        print("quotes.json is empty.")
        return False

    idx = state.get("quote_index", 0) % len(quotes)
    entry = quotes[idx]
    quote_text = html.escape(entry["quote"].strip())
    author = html.escape(entry.get("author", "अज्ञात").strip())

    message = (
        f"✨ <b>आज का प्रेरक विचार | {ist_date_str()}</b> ✨\n\n"
        f"“{quote_text}”\n"
        f"— <i>{author}</i>\n\n"
        + build_footer("#Motivation #Suvichar #HindiQuotes #ParidhiLive")
    )
    send_telegram_message(bot_token, chat_id, message, disable_preview=True)

    state["quote_index"] = (idx + 1) % len(quotes)
    print(f"Posted quote index {idx}.")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Telegram Channel Auto-Poster")
    parser.add_argument(
        "--mode",
        choices=["the_hindu", "yojana", "rajasthan", "rbse", "quote", "all"],
        required=True,
        help="Which automation task to run",
    )
    args = parser.parse_args()

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if not bot_token or not chat_id:
        raise EnvironmentError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables are required.")

    state = load_state()
    changed = False

    if args.mode in ("the_hindu", "all"):
        changed |= post_the_hindu(bot_token, chat_id, state)
    if args.mode in ("yojana", "all"):
        changed |= post_govt_yojana(bot_token, chat_id, state)
    if args.mode in ("rajasthan", "all"):
        changed |= post_rajasthan_ca(bot_token, chat_id, state)
    if args.mode in ("rbse", "all"):
        changed |= post_rbse_updates(bot_token, chat_id, state)
    if args.mode in ("quote", "all"):
        changed |= post_motivational_quote(bot_token, chat_id, state)

    if changed:
        save_state(state)


if __name__ == "__main__":
    main()
