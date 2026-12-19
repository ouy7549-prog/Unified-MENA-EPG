import re
import time
from datetime import datetime, timedelta, timezone
import xml.etree.ElementTree as ET
import requests

# --- إعدادات عامة ---
OUTPUT_FILE = "combined_epg_final.xml"
HEADERS = {"User-Agent": "Mozilla/5.0"}

# محارف التحكم غير المسموحة في XML 1.0 (يُسمح فقط بـ TAB \t و LF \n و CR \r)
_INVALID_XML_CHARS = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def clean_xml_text(value):
    """تنظيف النصوص والسمات من محارف التحكم غير الصالحة في XML 1.0."""
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return _INVALID_XML_CHARS.sub("", value)


def format_unix_time(unix_ts_ms, is_ms=True):
    """تحويل الطابع الزمني إلى تنسيق XMLTV"""
    ts = unix_ts_ms / 1000.0 if is_ms else unix_ts_ms
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return dt.strftime("%Y%m%d%H%M%S +0000")


def fetch_shahid(root):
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
        "49923518527492,414449,1029746,388567,388566,49923697660442"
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
            if root.find(f"channel[@id='{ch_id}']") is None:
                chan_el = ET.SubElement(root, "channel", id=ch_id)
                ET.SubElement(chan_el, "display-name").text = f"Shahid {raw_ch_id}"

            for p in channel.get("items", []):
                start = (
                    p["from"].split(".")[0].replace("-", "").replace(":", "").replace("T", "")
                    + " +0000"
                )
                stop = (
                    p["to"].split(".")[0].replace("-", "").replace(":", "").replace("T", "")
                    + " +0000"
                )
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


def fetch_starzplay(root):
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
            if root.find(f"channel[@id='{slug}']") is None:
                chan_el = ET.SubElement(root, "channel", id=slug)
                ET.SubElement(chan_el, "display-name").text = clean_xml_text(
                    channel.get("title") or slug
                )
                images = channel.get("images", [])
                if images:
                    logo = next((img for img in images if img.get("type") == "logo-png"), images[0])
                    ET.SubElement(chan_el, "icon", src=clean_xml_text(logo.get("url") or ""))

            for event in channel.get("events", []):
                prog = ET.SubElement(
                    root,
                    "programme",
                    start=format_unix_time(event.get("tsStart"), False),
                    stop=format_unix_time(event.get("tsEnd"), False),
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


def fetch_stc_tv_3_days(root):
    """جلب بيانات STC TV لـ 3 أيام متتالية"""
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

                if root.find(f"channel[@id='{ch_id}']") is None:
                    chan_el = ET.SubElement(root, "channel", id=ch_id)
                    ET.SubElement(chan_el, "display-name").text = f"STC Channel {raw_id}"

                for list_item in ch_data.get("listings", []):
                    start_t = list_item.get("startTime")
                    end_t = list_item.get("endTime")
                    if start_t and end_t:
                        prog = ET.SubElement(
                            root,
                            "programme",
                            start=format_unix_time(start_t),
                            stop=format_unix_time(end_t),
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


def main():
    print("🚀 بدء عملية الدمج لـ 3 أيام...")
    root = ET.Element("tv", {"generator-info-name": "Multi-Source EPG Generator"})

    fetch_shahid(root)
    fetch_starzplay(root)
    fetch_stc_tv_3_days(root)

    print("💾 جاري حفظ الملف النهائي...")
    ET.indent(root, space="  ")
    tree = ET.ElementTree(root)
    tree.write(OUTPUT_FILE, encoding="utf-8", xml_declaration=True)

    print(f"✅ تم بنجاح! الملف يحتوي الآن على برامج لـ 3 أيام: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
