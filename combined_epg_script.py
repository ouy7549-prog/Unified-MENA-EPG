#!/usr/bin/env python3
"""
Merged XMLTV EPG Generator:
- Shahid
- Starzplay
- STC TV (3 days)
- Al Jazeera (Apollo state extraction, AST +0300)

Usage:
  python combined_epg.py
  python combined_epg.py --output combined_epg_final.xml
  python combined_epg.py --aljazeera-input page.html
"""

import argparse
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# --- إعدادات عامة ---
DEFAULT_OUTPUT_FILE = "combined_epg_final.xml"
HEADERS = {"User-Agent": "Mozilla/5.0"}

ALJAZEERA_LIVE_URL = "https://www.aljazeera.net/video/live"
ALJAZEERA_ORIGIN = "https://www.aljazeera.net"
ALJAZEERA_TZ_OFFSET = "+0300"
ALJAZEERA_CHANNEL_ID_MAP = {
    "schedule": "aljazeera.net",
    "schedule-ajnow": "aljazeera-now.net",
    "schedule-ajdoc": "aljazeera-doc.net",
}

# محارف التحكم غير المسموحة في XML 1.0 (يُسمح فقط بـ TAB \t و LF \n و CR \r)
_INVALID_XML_CHARS = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def clean_xml_text(value):
    """تنظيف النصوص والسمات من محارف التحكم غير الصالحة في XML 1.0."""
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return _INVALID_XML_CHARS.sub("", value)


def format_unix_time(unix_ts_ms, is_ms=True, offset_str=" +0000"):
    """تحويل الطابع الزمني إلى تنسيق XMLTV."""
    ts = unix_ts_ms / 1000.0 if is_ms else unix_ts_ms
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return f"{dt.strftime('%Y%m%d%H%M%S')}{offset_str}"


def ensure_channel(root, seen_channels, channel_id, display_name, icon_url=None, lang=None):
    """إضافة عنصر قناة مرة واحدة فقط."""
    clean_id = clean_xml_text(channel_id)
    if not clean_id or clean_id in seen_channels:
        return
    seen_channels.add(clean_id)
    chan_el = ET.SubElement(root, "channel", id=clean_id)
    attrs = {"lang": lang} if lang else {}
    ET.SubElement(chan_el, "display-name", **attrs).text = clean_xml_text(display_name)
    if icon_url:
        ET.SubElement(chan_el, "icon", src=clean_xml_text(icon_url))


def fetch_shahid(root, seen_channels):
    print("📡 جاري جلب بيانات Shahid...")
    channel_ids = (
        "387238,387251,387296,387290,387293,49923122575716,387294,387937,400919,"
        "946945,946940,946938,995495,999927,49923088749329,49923068171559,"
        "49923697545394,946946,49923697648201,49923697657389,946942,49923691806580,"
        "49923697659290,49923120452582,49923088717401,49923088781412,49923697650617,"
        "49923697642137,49923088814140,49923697342447,49923712885383,969745,977946,"
        "975435,963543,1005232,49923086870104,988045,992538,983124,976272,409385,"
        "409390,387286,387288,946948,862837,49923569816895,1003218,49923693965985,"
        "49923446898171,49923639151416,997605,1001845,49923434082342,409387,418308,"
        "400917,400921,400924,989622,986064,986069,951783,49922904934759,986346,"
        "986014,986024,49923172117967,49922763891977,49923172215352,49922763510387,"
        "49923518527492,414449,1029746,388567,388566,49923697660442,49924374765105"
    )
    now = datetime.now(timezone.utc)
    from_date = (now - timedelta(days=1)).strftime("%Y-%m-%dT00:00:00.000Z")
    to_date = (now + timedelta(days=2)).strftime("%Y-%m-%dT23:59:59.000Z")
    url = (
        f"https://api3.shahid.net/proxy/v2.1/shahid-epg-api/"
        f"?csvChannelIds={channel_ids}&language=ar&from={from_date}&to={to_date}&country=SA"
    )

    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json().get("items", [])
        for channel in data:
            raw_ch_id = clean_xml_text(channel.get("channelId"))
            ch_id = f"Shahid_{raw_ch_id}"
            ensure_channel(root, seen_channels, ch_id, f"Shahid {raw_ch_id}")

            for p in channel.get("items", []):
                raw_from = p.get("from")
                raw_to = p.get("to")
                if not raw_from or not raw_to:
                    continue
                start = raw_from.split(".")[0].replace("-", "").replace(":", "").replace("T", "") + " +0000"
                stop = raw_to.split(".")[0].replace("-", "").replace(":", "").replace("T", "") + " +0000"
                prog = ET.SubElement(root, "programme", start=start, stop=stop, channel=ch_id)
                ET.SubElement(prog, "title", lang="ar").text = clean_xml_text(p.get("title") or "N/A")
                ET.SubElement(prog, "desc", lang="ar").text = clean_xml_text(p.get("description") or "")
                if p.get("productPoster"):
                    img = (
                        p["productPoster"]
                        .replace("{height}", "400")
                        .replace("{width}", "600")
                        .replace("{croppingPoint}", "original")
                    )
                    ET.SubElement(prog, "icon", src=clean_xml_text(img))
    except Exception as e:
        print(f"⚠️ خطأ في Shahid: {e}")


def fetch_starzplay(root, seen_channels):
    print("📡 جاري جلب بيانات Starzplay...")
    base_url = "https://epg.aws.playco.com/api/v1.1/epg/category/events/web-epg-scraper-sp"
    now_ts = int(time.time())
    params = {
        "ts_start": now_ts - 86400,
        "ts_end": now_ts + (86400 * 3),
        "lang": "ar",
        "pg": 18,
        "category": "all",
        "page": 1,
        "limit": 40,
        "x-geo-country": "SA",
    }

    try:
        resp = requests.get(base_url, params=params, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        for channel in data.get("data", []):
            raw_slug = clean_xml_text(channel.get("slug"))
            slug = f"Starz_{raw_slug}"
            logo_url = None
            images = channel.get("images", [])
            if images:
                logo = next((img for img in images if img.get("type") == "logo-png"), images[0])
                logo_url = logo.get("url") or ""
            ensure_channel(
                root,
                seen_channels,
                slug,
                channel.get("title") or slug,
                icon_url=logo_url,
            )

            for event in channel.get("events", []):
                if event.get("tsStart") is None or event.get("tsEnd") is None:
                    continue
                prog = ET.SubElement(
                    root,
                    "programme",
                    start=format_unix_time(event.get("tsStart"), is_ms=False),
                    stop=format_unix_time(event.get("tsEnd"), is_ms=False),
                    channel=slug,
                )
                ET.SubElement(prog, "title", lang="ar").text = clean_xml_text(
                    event.get("title") or "Unknown"
                )
                ET.SubElement(prog, "desc", lang="ar").text = clean_xml_text(
                    event.get("description") or ""
                )
                if event.get("images"):
                    ET.SubElement(
                        prog, "icon", src=clean_xml_text(event["images"][0].get("url") or "")
                    )
    except Exception as e:
        print(f"⚠️ خطأ في Starzplay: {e}")


def fetch_stc_tv_3_days(root, seen_channels):
    """جلب بيانات STC TV لـ 3 أيام متتالية."""
    for i in range(3):
        date_str = (datetime.now(timezone.utc) + timedelta(days=i)).strftime("%Y-%m-%d")
        print(f"📡 [STC TV] جاري جلب بيانات يوم: {date_str}...")
        url = (
            f"https://prod-cdn-content-api.intigral-ott.net/content-api-3.0.1/channels/schedules/"
            f"{date_str}/3?apikey=GDMPrdExy0sVDlZMzNDdUyZ&country=SA"
        )

        try:
            resp = requests.get(url, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            for ch_data in data:
                raw_id = clean_xml_text(ch_data.get("channelId", "").split("/")[-1])
                ch_id = f"STC_{raw_id}"
                ensure_channel(root, seen_channels, ch_id, f"STC Channel {raw_id}")

                for list_item in ch_data.get("listings", []):
                    start_t = list_item.get("startTime")
                    end_t = list_item.get("endTime")
                    if start_t and end_t:
                        prog = ET.SubElement(
                            root,
                            "programme",
                            start=format_unix_time(start_t, is_ms=True),
                            stop=format_unix_time(end_t, is_ms=True),
                            channel=ch_id,
                        )
                        title = (
                            list_item.get("localizedTitle", {}).get("ar")
                            or list_item.get("title")
                            or ""
                        )
                        ET.SubElement(prog, "title", lang="ar").text = clean_xml_text(title)
                        desc = (
                            list_item.get("localizedDescription", {}).get("ar")
                            or list_item.get("description")
                            or ""
                        )
                        if desc:
                            ET.SubElement(prog, "desc", lang="ar").text = clean_xml_text(desc)
                        imgs = list_item.get("images", [])
                        if imgs:
                            ET.SubElement(
                                prog, "icon", src=clean_xml_text(imgs[0].get("imageUrl") or "")
                            )
        except Exception as e:
            print(f"⚠️ خطأ في STC TV ليوم {date_str}: {e}")


# --- قسم الجزيرة ---
def _parse_timeslot_minutes(timeslot):
    m = re.match(r"^(\d{1,2}):(\d{1,2})", str(timeslot or "").strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _parse_duration_seconds(duration):
    parts = str(duration or "").strip().split(":")
    if len(parts) < 2:
        return None
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    h = nums[0]
    m = nums[1]
    s = nums[2] if len(nums) > 2 else 0
    total = h * 3600 + m * 60 + s
    if total <= 0 or total >= 12 * 3600:
        return None
    return total


def _extract_apollo_state(html):
    m = re.search(
        r'window\.__APOLLO_STATE__\s*=\s*JSON\.parse\(("[\s\S]*?")\)\s*;',
        html,
    )
    if not m:
        raise ValueError("Could not locate window.__APOLLO_STATE__ in the HTML page.")
    inner_json = json.loads(m.group(1))
    return json.loads(inner_json)


def _resolve_aljazeera_channel_id(channel, index):
    epg_slug = channel.get("epgSlug")
    if epg_slug and epg_slug in ALJAZEERA_CHANNEL_ID_MAP:
        return ALJAZEERA_CHANNEL_ID_MAP[epg_slug]
    if epg_slug:
        return f"aljazeera-{epg_slug}.net"
    playback_url = channel.get("bcPlaybackUrl") or ""
    m = re.search(r"/([A-Za-z0-9_-]+)/index\.m3u8", playback_url, re.IGNORECASE)
    if m:
        return f"aljazeera-{m.group(1).lower()}.net"
    return f"aljazeera-ch-{index + 1}.net"


def _resolve_aljazeera_icon_url(channel, state):
    ref = (
        (channel.get("channelImage") or {}).get("__ref")
        or (channel.get("featuredImage") or {}).get("__ref")
    )
    if not ref:
        return None
    media = state.get(ref) or {}
    src = media.get("sourceUrl")
    if not src:
        return None
    if re.match(r"^https?://", src, re.IGNORECASE):
        return src
    return f"{ALJAZEERA_ORIGIN}{'' if src.startswith('/') else '/'}{src}"


def _build_aljazeera_programmes(raw_schedule):
    if not isinstance(raw_schedule, list) or not raw_schedule:
        return []

    by_day = {}
    for item in raw_schedule:
        key = str(item.get("startDate") or item.get("showDay") or "")
        by_day.setdefault(key, []).append(item)

    events = []
    for items in by_day.values():
        day_rollover = 0
        prev_minutes = -1
        for item in items:
            raw_start = item.get("startDate")
            mins = _parse_timeslot_minutes(item.get("showTimeslot", ""))
            title = str(item.get("showName") or "").strip()
            if raw_start is None or mins is None or not title:
                continue
            try:
                base_sec = int(float(raw_start))
            except (TypeError, ValueError):
                continue

            if prev_minutes != -1 and mins < prev_minutes:
                day_rollover += 1
            prev_minutes = mins

            events.append(
                {
                    "start_sec": base_sec + day_rollover * 86400 + mins * 60,
                    "title": title,
                    "duration_sec": _parse_duration_seconds(item.get("duration", "")),
                }
            )

    events.sort(key=lambda e: e["start_sec"])

    unique = []
    for ev in events:
        if not unique or unique[-1]["start_sec"] != ev["start_sec"]:
            unique.append(ev)

    programmes = []
    for i, ev in enumerate(unique):
        nxt = unique[i + 1] if i + 1 < len(unique) else None
        if nxt and 0 < (nxt["start_sec"] - ev["start_sec"]) <= 12 * 3600:
            stop_sec = nxt["start_sec"]
        elif ev["duration_sec"]:
            stop_sec = ev["start_sec"] + ev["duration_sec"]
        else:
            stop_sec = ev["start_sec"] + 3600

        programmes.append(
            {
                "title": ev["title"],
                "start_sec": ev["start_sec"],
                "stop_sec": stop_sec,
            }
        )
    return programmes


def _fetch_aljazeera_html():
    req = urllib.request.Request(
        ALJAZEERA_LIVE_URL,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_aljazeera(root, seen_channels, local_html_path=None):
    print("📡 جاري جلب بيانات Al Jazeera...")
    try:
        if local_html_path:
            html = Path(local_html_path).read_text(encoding="utf-8")
        else:
            html = _fetch_aljazeera_html()

        state = _extract_apollo_state(html)
        live_post = next(
            (
                entry
                for entry in state.values()
                if isinstance(entry, dict)
                and entry.get("__typename") == "Post"
                and isinstance(entry.get("liveBroadcastPlayers"), list)
            ),
            None,
        )
        if not live_post:
            raise ValueError("Could not find liveBroadcastPlayers in Apollo state.")

        for idx, ch in enumerate(live_post["liveBroadcastPlayers"]):
            ch_id = _resolve_aljazeera_channel_id(ch, idx)
            title = str(ch.get("title") or f"Channel {idx + 1}").strip()
            icon_url = _resolve_aljazeera_icon_url(ch, state)
            ensure_channel(root, seen_channels, ch_id, title, icon_url=icon_url, lang="ar")

            sched_key = next((k for k in ch.keys() if k.startswith("schedule")), None)
            raw_schedule = ch.get(sched_key, []) if sched_key else []
            for prog_data in _build_aljazeera_programmes(raw_schedule):
                prog = ET.SubElement(
                    root,
                    "programme",
                    start=format_unix_time(
                        prog_data["start_sec"],
                        is_ms=False,
                        offset_str=f" {ALJAZEERA_TZ_OFFSET}",
                    ),
                    stop=format_unix_time(
                        prog_data["stop_sec"],
                        is_ms=False,
                        offset_str=f" {ALJAZEERA_TZ_OFFSET}",
                    ),
                    channel=clean_xml_text(ch_id),
                )
                ET.SubElement(prog, "title", lang="ar").text = clean_xml_text(prog_data["title"])
    except Exception as e:
        print(f"⚠️ خطأ في Al Jazeera: {e}")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Merge Shahid, Starzplay, STC TV, and Al Jazeera EPG into XMLTV."
    )
    parser.add_argument(
        "-o",
        "--output",
        default=DEFAULT_OUTPUT_FILE,
        help="مسار ملف XMLTV الناتج.",
    )
    parser.add_argument(
        "--aljazeera-input",
        help="قراءة HTML الخاص بالجزيرة من ملف محلي بدلاً من التحميل المباشر.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    print("🚀 بدء عملية الدمج...")

    root = ET.Element(
        "tv",
        {
            "source-info-url": ALJAZEERA_LIVE_URL,
            "generator-info-name": "Multi-Source EPG Generator",
        },
    )
    seen_channels = set()

    fetch_shahid(root, seen_channels)
    fetch_starzplay(root, seen_channels)
    fetch_stc_tv_3_days(root, seen_channels)
    fetch_aljazeera(root, seen_channels, local_html_path=args.aljazeera_input)

    print("💾 جاري حفظ الملف النهائي...")
    ET.indent(root, space="  ")
    tree = ET.ElementTree(root)
    out_path = Path(args.output).resolve()
    tree.write(out_path, encoding="utf-8", xml_declaration=True)

    channel_count = len(root.findall("channel"))
    prog_count = len(root.findall("programme"))
    print(f"✅ تم بنجاح! {channel_count} قناة و {prog_count} برنامج في: {out_path}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
