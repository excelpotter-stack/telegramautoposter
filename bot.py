import argparse
import html
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import requests

STATE_FILE = Path("state.json")
QUOTES_FILE = Path("quotes.json")

PIB_HINDI_RSS = "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=2&Regid=3"
DD_NEWS_RSS = "https://ddnews.gov.in/rss-feeds/"

REQUEST_TIMEOUT = 20
HEADERS = {"User-Agent": "TelegramAutoPoster/1.0"}


def load_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        with STATE_FILE.open("r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "posted_news_links": [],
        "quote_index": 0,
    }


def save_state(state: dict[str, Any]) -> None:
    state["posted_news_links"] = state.get("posted_news_links", [])[-200:]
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


def fetch_rss_items(url: str, limit: int = 10) -> list[dict[str, str]]:
    resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)

    items: list[dict[str, str]] = []
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if title and link:
            items.append({"title": title, "link": link})
    return items


def post_current_affairs(bot_token: str, chat_id: str, state: dict[str, Any]) -> bool:
    posted_links = set(state.get("posted_news_links", []))
    new_items: list[dict[str, str]] = []

    for source_name, feed_url in [("PIB हिंदी", PIB_HINDI_RSS), ("DD न्यूज़", DD_NEWS_RSS)]:
        try:
            for item in fetch_rss_items(feed_url, limit=8):
                if item["link"] not in posted_links:
                    item["source"] = source_name
                    new_items.append(item)
                    posted_links.add(item["link"])
                if len(new_items) >= 6:
                    break
        except Exception as exc:
            print(f"Warning: failed to fetch {source_name}: {exc}", file=sys.stderr)
        if len(new_items) >= 6:
            break

    if not new_items:
        print("No new Hindi current affairs items found.")
        return False

    lines = ["📰 <b>आज के प्रमुख करेंट अफेयर्स (Hindi Current Affairs)</b>\n"]
    for idx, item in enumerate(new_items, start=1):
        safe_title = html.escape(item["title"])
        safe_link = html.escape(item["link"], quote=True)
        safe_source = html.escape(item["source"])
        lines.append(f"{idx}. <a href=\"{safe_link}\">{safe_title}</a> <i>({safe_source})</i>")

    lines.append("\n📌 <b>Paridhi</b> | <i>सपनों से सफलता तक ✨</i>")
    lines.append("#Paridhi #CurrentAffairs #HindiGK #DailyUpdates")
    send_telegram_message(bot_token, chat_id, "\n".join(lines), disable_preview=True)

    state["posted_news_links"].extend(item["link"] for item in new_items)
    print(f"Posted {len(new_items)} current affairs items.")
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
        "✨ <b>आज का प्रेरक विचार</b> ✨\n\n"
        f"“{quote_text}”\n"
        f"— <i>{author}</i>\n\n"
        "📌 <b>Paridhi</b> | <i>सपनों से सफलता तक ✨</i>\n"
        "#Paridhi #Motivation #Suvichar #HindiQuotes"
    )
    send_telegram_message(bot_token, chat_id, message, disable_preview=True)

    state["quote_index"] = (idx + 1) % len(quotes)
    print(f"Posted quote index {idx}.")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Telegram Channel Auto-Poster")
    parser.add_argument(
        "--mode",
        choices=["current_affairs", "quote", "all"],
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

    if args.mode in ("current_affairs", "all"):
        changed |= post_current_affairs(bot_token, chat_id, state)
    if args.mode in ("quote", "all"):
        changed |= post_motivational_quote(bot_token, chat_id, state)

    if changed:
        save_state(state)


if __name__ == "__main__":
    main()
