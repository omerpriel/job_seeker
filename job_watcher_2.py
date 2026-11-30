#!/usr/bin/env python3
"""
job_watcher.py - בודק משרות סטודנט בהנדסת חשמל באתרי חברות גדולות ושולח התראה בטלגרם.

שימוש:
  python3 job_watcher.py                 # ריצה רגילה (מה ש-launchd מריץ כל חצי שעה)
  python3 job_watcher.py --test          # בדיקה: מראה כמה משרות נמצאו בכל אתר, בלי לשלוח ובלי לשמור
  python3 job_watcher.py --setup-telegram <BOT_TOKEN>   # שומר את הטוקן ומזהה אוטומטית את ה-chat id
  python3 job_watcher.py --force         # להריץ גם מחוץ לשעות 7:00-21:00

בלי תלויות חיצוניות - רק ספריית התקן של Python.
"""
import json
import os
import re
import ssl
import sys
import html
import time
import urllib.parse
import urllib.request
from datetime import datetime
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Jerusalem")
except Exception:
    TZ = None


def now_il():
    return datetime.now(TZ) if TZ else datetime.now()

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
SEEN_PATH = os.path.join(HERE, "seen_jobs.json")
LOG_PATH = os.path.join(HERE, "job_watcher.log")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")

# ---------------------------------------------------------------------------
# מקורות. אפשר להוסיף/להסיר חברות כאן.
#   workday  - API ציבורי של Workday (Intel, NVIDIA, Marvell, Broadcom, KLA)
#   eightfold- API ציבורי של Eightfold (Qualcomm, Microsoft)
#   amazon   - API החיפוש של amazon.jobs
#   links    - מוריד עמוד תוצאות ומוצא קישורים למשרות לפי תבנית (Google, Apple, ועוד)
# ---------------------------------------------------------------------------
SOURCES = [
    {"company": "Intel",    "type": "workday", "host": "intel.wd1.myworkdayjobs.com",    "tenant": "intel",    "site": "External"},
    {"company": "NVIDIA",   "type": "workday", "host": "nvidia.wd5.myworkdayjobs.com",   "tenant": "nvidia",   "site": "NVIDIAExternalCareerSite"},
    {"company": "Marvell",  "type": "workday", "host": "marvell.wd1.myworkdayjobs.com",  "tenant": "marvell",  "site": "MarvellCareers2"},
    {"company": "Broadcom", "type": "workday", "host": "broadcom.wd1.myworkdayjobs.com", "tenant": "broadcom", "site": "External_Career"},
    {"company": "KLA",      "type": "workday", "host": "kla.wd1.myworkdayjobs.com",      "tenant": "kla",      "site": "Search"},

    {"company": "Qualcomm",  "type": "eightfold", "base": "https://careers.qualcomm.com",       "domain": "qualcomm.com"},
    {"company": "Microsoft", "type": "eightfold", "base": "https://apply.careers.microsoft.com", "domain": "microsoft.com"},

    {"company": "Amazon", "type": "amazon"},

    {"company": "Google", "type": "links",
     "urls": ["https://www.google.com/about/careers/applications/jobs/results/?q=student&location=Israel",
              "https://www.google.com/about/careers/applications/jobs/results/?q=intern&location=Israel"],
     "pattern": r'href="(?:\./)?(jobs/results/\d+-[^"?#]+)',
     "prefix": "https://www.google.com/about/careers/applications/"},
    {"company": "Apple", "type": "links",
     "urls": ["https://jobs.apple.com/en-il/search?location=israel-ISR&key=student",
              "https://jobs.apple.com/en-il/search?location=israel-ISR&key=intern"],
     "pattern": r'href="(/en-il/details/[^"?#]+)',
     "prefix": "https://jobs.apple.com"},
    {"company": "Meta", "type": "links",
     "urls": ["https://www.metacareers.com/jobs?q=student&offices[0]=Tel%20Aviv%2C%20Israel"],
     "pattern": r'href="(/jobs/\d+/?)"',
     "prefix": "https://www.metacareers.com"},
    {"company": "Mobileye", "type": "links",
     "urls": ["https://careers.mobileye.com/jobs?search=student"],
     "pattern": r'href="((?:https://careers\.mobileye\.com)?/jobs/[^"?#]+)"',
     "prefix": "https://careers.mobileye.com"},
    {"company": "Elbit", "type": "links",
     "urls": ["https://elbitsystemscareer.com/search-results/?keyword=%D7%A1%D7%98%D7%95%D7%93%D7%A0%D7%98"],
     "pattern": r'href="([^"]*(?:job|position|משרה)[^"]*)"',
     "prefix": "https://elbitsystemscareer.com"},
    {"company": "Rafael", "type": "links",
     "urls": ["https://career.rafael.co.il/?s=%D7%A1%D7%98%D7%95%D7%93%D7%A0%D7%98"],
     "pattern": r'href="([^"]*(?:job|position|career)[^"]*)"',
     "prefix": "https://career.rafael.co.il"},
    {"company": "IAI", "type": "links",
     "urls": ["https://jobs.iai.co.il/?s=%D7%A1%D7%98%D7%95%D7%93%D7%A0%D7%98"],
     "pattern": r'href="([^"]*(?:job|position|career)[^"]*)"',
     "prefix": "https://jobs.iai.co.il"},
]

# ---------------------------------------------------------------------------
# סינון רלוונטיות
# ---------------------------------------------------------------------------
STUDENT_WORDS = [
    "student", "intern", "internship", "co-op", "graduate trainee", "undergrad",
    "סטודנט", "סטודנטית", "סטודנטים", "התמחות", "מתמחה",
]
EE_WORDS = [
    "electrical", "electronic", "hardware", "hw ", " hw", "vlsi", "asic", "fpga", "rtl",
    "verification", "validation", "embedded", "firmware", "analog", "mixed signal", "mixed-signal",
    "rf ", " rf", "circuit", "board", "pcb", "physical design", "chip", "silicon", "soc",
    "power", "signal processing", "dsp", "semiconductor", "layout", "dft", "post-silicon",
    "pre-silicon", "test engineer", "system engineer", "systems engineer", "hardware design",
    "חשמל", "אלקטרוניקה", "חומרה", "מעגלים", "שבבים", "משובצ", "בדיקות", "אימות", "מערכות",
]
EXCLUDE_WORDS = [
    "marketing", "finance", "accounting", "legal", "lawyer", "human resources", " hr ",
    "recruit", "sales", "procurement", "logistic", "admin", "economics", "business analyst",
    "שיווק", "כספים", "הנהלת חשבונות", "משפט", "גיוס", "משאבי אנוש", "רכש", "לוגיסטיקה", "מכירות",
]
# משרות לתואר שני / דוקטורט - נבדק רק בכותרת, כי בתיאור לרוב כתוב "BSc/MSc" גם במשרות לתואר ראשון.
ADVANCED_DEGREE_RE = re.compile(
    r"(\bm\.?\s?sc\b|\bm\.s\.?(?=\W|$)|\bms\s+student|\bmaster'?s?\b|\bph\.?\s?d\b|\bdoctora[lt]e?\b|"
    r"\bpost-?doc|\bmba\b|תואר\s*שני|תואר\s*שלישי|מסטרנט|דוקטורנט|דוקטורט|פוסט.?דוק)",
    re.I)

# מרכז הארץ. משרה שהמיקום שלה רק "Israel" (בלי עיר) גם נכללת, כדי לא לפספס.
CENTER_LOCATIONS = [
    "tel aviv", "tel-aviv", "herzliya", "herzlia", "petah tikva", "petach tikva", "petah-tikva",
    "ramat gan", "givatayim", "bnei brak", "holon", "bat yam", "rishon", "rehovot", "ness ziona",
    "lod", "yehud", "or yehuda", "airport city", "ra'anana", "raanana", "kfar saba", "hod hasharon",
    "netanya", "rosh haayin", "rosh ha'ayin", "modiin", "kiryat ono", "ramat hasharon",
    "תל אביב", "הרצליה", "פתח תקווה", "פתח תקוה", "רמת גן", "גבעתיים", "בני ברק", "חולון", "בת ים",
    "ראשון", "רחובות", "נס ציונה", "לוד", "יהוד", "אור יהודה", "רעננה", "כפר סבא", "הוד השרון",
    "נתניה", "ראש העין", "מודיעין", "קריית אונו", "רמת השרון",
]
OTHER_ISRAEL_CITIES = [
    "haifa", "yokneam", "jerusalem", "kiryat gat", "beer sheva", "be'er sheva", "beersheba",
    "caesarea", "migdal haemek", "karmiel", "nazareth", "omer", "dimona",
    "חיפה", "יקנעם", "ירושלים", "קריית גת", "באר שבע", "קיסריה", "מגדל העמק", "כרמיאל",
]


def norm(s):
    return " " + re.sub(r"\s+", " ", (s or "").lower()) + " "


def has_any(text, words):
    t = norm(text)
    return any(w in t for w in words)


def is_relevant(job, cfg):
    title = job.get("title", "")
    desc = job.get("description", "")
    loc = job.get("location", "")
    if not has_any(title, STUDENT_WORDS):
        return False
    if has_any(title, EXCLUDE_WORDS):
        return False
    if ADVANCED_DEGREE_RE.search(title):
        return False
    # תחום: מילת חשמל בכותרת או בתיאור. אם אין תיאור בכלל - נותנים ליהנות מהספק.
    if not has_any(title + " " + desc, EE_WORDS) and desc:
        return False
    if cfg.get("only_center", True) and loc:
        l = norm(loc)
        if has_any(l, CENTER_LOCATIONS):
            return True
        if has_any(l, OTHER_ISRAEL_CITIES):
            return False
        # מיקום אחר שאינו בישראל
        if "israel" not in l and "ישראל" not in l and "il" not in l.split():
            return False
    return True


# ---------------------------------------------------------------------------
# רשת
# ---------------------------------------------------------------------------
def ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


CTX = ssl_ctx()


def http(url, data=None, headers=None, timeout=25):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,he;q=0.8"}
    if headers:
        h.update(headers)
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        h.setdefault("Content-Type", "application/json")
        h.setdefault("Accept", "application/json")
    req = urllib.request.Request(url, data=body, headers=h)
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return r.read().decode("utf-8", errors="replace")


def strip_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or ""))


# ---------------------------------------------------------------------------
# מתאמים לכל סוג אתר. כל אחד מחזיר רשימת dict: id, title, url, location, description
# ---------------------------------------------------------------------------
def fetch_workday(src):
    api = f"https://{src['host']}/wday/cxs/{src['tenant']}/{src['site']}/jobs"
    jobs = {}
    for q in ("student israel", "intern israel"):
        for offset in (0, 20, 40):
            res = json.loads(http(api, {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": q}))
            posts = res.get("jobPostings", [])
            for p in posts:
                path = p.get("externalPath", "")
                jobs[path] = {
                    "id": f"{src['company']}:{path}",
                    "title": p.get("title", ""),
                    "url": f"https://{src['host']}/{src['site']}{path}",
                    "location": p.get("locationsText", ""),
                    "description": "",
                }
            if len(posts) < 20:
                break
    return list(jobs.values())


def fetch_eightfold(src):
    jobs = {}
    for q in ("student", "intern"):
        url = (f"{src['base']}/api/apply/v2/jobs?domain={src['domain']}"
               f"&query={q}&location=Israel&start=0&num=50&sort_by=timestamp")
        res = json.loads(http(url, headers={"Accept": "application/json"}))
        for p in res.get("positions", []):
            jid = str(p.get("id"))
            jobs[jid] = {
                "id": f"{src['company']}:{jid}",
                "title": p.get("name", ""),
                "url": p.get("canonicalPositionUrl") or f"{src['base']}/careers?pid={jid}&domain={src['domain']}",
                "location": p.get("location", "") or ", ".join(p.get("locations", []) or []),
                "description": strip_tags(p.get("job_description", ""))[:2000],
            }
    return list(jobs.values())


def fetch_amazon(src):
    jobs = {}
    for q in ("student", "intern"):
        url = ("https://www.amazon.jobs/en/search.json?"
               + urllib.parse.urlencode({"base_query": q, "country[]": "ISR", "result_limit": 100,
                                         "sort": "recent"}))
        res = json.loads(http(url, headers={"Accept": "application/json"}))
        for p in res.get("jobs", []):
            jid = str(p.get("id_icims") or p.get("id"))
            jobs[jid] = {
                "id": f"Amazon:{jid}",
                "title": p.get("title", ""),
                "url": "https://www.amazon.jobs" + p.get("job_path", ""),
                "location": p.get("normalized_location") or p.get("location", ""),
                "description": strip_tags((p.get("description_short") or "") + " " + (p.get("basic_qualifications") or "")),
            }
    return list(jobs.values())


def fetch_links(src):
    """עמוד תוצאות רגיל: מוצא קישורים למשרות ואת הטקסט שלהם."""
    jobs = {}
    pat = re.compile(src["pattern"], re.I)
    for page_url in src["urls"]:
        page = http(page_url)
        for m in pat.finditer(page):
            href = html.unescape(m.group(1))
            full = href if href.startswith("http") else src["prefix"].rstrip("/") + "/" + href.lstrip("/")
            if full in jobs:
                continue
            # כותרת: טקסט הקישור, או הטקסט שמיד אחריו, או ה-slug מה-URL
            tail = page[m.end(): m.end() + 1500]
            text = strip_tags(tail.split("</a>")[0].split(">", 1)[-1])
            text = re.sub(r"\s+", " ", text).strip()
            if len(text) < 4:
                text = urllib.parse.unquote(full.rstrip("/").split("/")[-1])
                text = re.sub(r"^\d+-", "", text).replace("-", " ")
            jobs[full] = {"id": f"{src['company']}:{full}", "title": text[:200], "url": full,
                          "location": "", "description": ""}
    return list(jobs.values())


FETCHERS = {"workday": fetch_workday, "eightfold": fetch_eightfold,
            "amazon": fetch_amazon, "links": fetch_links}


# ---------------------------------------------------------------------------
# טלגרם, קבצים, לוג
# ---------------------------------------------------------------------------
def log(msg):
    line = f"{now_il():%Y-%m-%d %H:%M:%S} {msg}"
    print(line)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        # שומר רק את 2000 השורות האחרונות
        with open(LOG_PATH, encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) > 2500:
            with open(LOG_PATH, "w", encoding="utf-8") as f:
                f.writelines(lines[-2000:])
    except Exception:
        pass


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def telegram(cfg, text):
    token, chat = cfg.get("telegram_token"), cfg.get("telegram_chat_id")
    if not token or not chat:
        log("Telegram not configured - message not sent")
        return
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) > 3800:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        chunks.append(cur)
    for c in chunks:
        http(f"https://api.telegram.org/bot{token}/sendMessage",
             {"chat_id": chat, "text": c, "parse_mode": "HTML", "disable_web_page_preview": True})


def fmt_job(j):
    loc = f" · {html.escape(j['location'])}" if j.get("location") else ""
    return f"• <b>{html.escape(j['company'])}</b> – <a href=\"{html.escape(j['url'])}\">{html.escape(j['title'])}</a>{loc}"


def setup_telegram(token):
    cfg = load_json(CONFIG_PATH, {})
    cfg["telegram_token"] = token.strip()
    print("שלח עכשיו הודעה כלשהי (למשל 'היי') לבוט שלך בטלגרם. מחכה עד דקה...")
    chat = None
    for _ in range(20):
        res = json.loads(http(f"https://api.telegram.org/bot{token}/getUpdates"))
        for u in reversed(res.get("result", [])):
            m = u.get("message") or u.get("edited_message")
            if m:
                chat = m["chat"]["id"]
                break
        if chat:
            break
        time.sleep(3)
    if not chat:
        print("לא התקבלה הודעה. ודא ששלחת הודעה לבוט ונסה שוב.")
        sys.exit(1)
    cfg["telegram_chat_id"] = chat
    cfg.setdefault("only_center", True)
    save_json(CONFIG_PATH, cfg)
    telegram(cfg, "✅ בוט המשרות מחובר! תקבל כאן עדכונים על משרות סטודנט חדשות בחשמל.")
    print(f"מעולה! chat id = {chat}. נשלחה הודעת בדיקה לטלגרם.")


# ---------------------------------------------------------------------------
# ריצה
# ---------------------------------------------------------------------------
def run(test=False, force=False):
    cfg = load_json(CONFIG_PATH, {"only_center": True})
    # ב-GitHub Actions הטוקן וה-chat id מגיעים מ-Secrets
    if os.environ.get("TELEGRAM_TOKEN"):
        cfg["telegram_token"] = os.environ["TELEGRAM_TOKEN"].strip()
    if os.environ.get("TELEGRAM_CHAT_ID"):
        cfg["telegram_chat_id"] = os.environ["TELEGRAM_CHAT_ID"].strip()
    now = now_il()
    minutes = now.hour * 60 + now.minute
    if not (test or force) and not (7 * 60 <= minutes <= 21 * 60 + 20):
        log("outside 07:00-21:00, skipping")
        return

    state = load_json(SEEN_PATH, {"seen": {}, "failures": {}, "initialized": False})
    seen, failures = state["seen"], state["failures"]
    first_run = not state.get("initialized")

    new_jobs, total_relevant = [], 0
    for src in SOURCES:
        name = src["company"]
        try:
            jobs = FETCHERS[src["type"]](src)
            relevant = []
            for j in jobs:
                j["company"] = name
                if is_relevant(j, cfg):
                    relevant.append(j)
            total_relevant += len(relevant)
            if not test:
                log(f"{name}: OK fetched={len(jobs)} relevant={len(relevant)}")
            if test:
                print(f"  {name:<10} OK   fetched={len(jobs):<4} relevant={len(relevant)}")
                for j in relevant[:5]:
                    print(f"      - {j['title']}  [{j['location']}]")
            for j in relevant:
                if j["id"] not in seen:
                    new_jobs.append(j)
                    seen[j["id"]] = {"title": j["title"], "url": j["url"], "first_seen": now.isoformat(timespec="minutes")}
            if failures.get(name, 0) >= 6 and not test:
                telegram(cfg, f"ℹ️ האתר של {name} חזר לעבוד.")
            failures[name] = 0
        except Exception as e:
            failures[name] = failures.get(name, 0) + 1
            msg = f"{type(e).__name__}: {str(e)[:150]}"
            if test:
                print(f"  {name:<10} FAIL {msg}")
            else:
                log(f"{name} failed ({failures[name]}x): {msg}")
            # התראה אחת אחרי ~3 שעות של כישלונות רצופים
            if failures[name] == 6 and not test:
                try:
                    telegram(cfg, f"⚠️ לא מצליח לבדוק את {name} כבר 3 שעות ({html.escape(msg)}). ייתכן שהאתר השתנה.")
                except Exception:
                    pass

    if test:
        print(f"\nסה\"כ משרות רלוונטיות כרגע: {total_relevant} (במצב בדיקה לא נשמר ולא נשלח כלום)")
        return

    if new_jobs:
        if first_run:
            header = f"🔎 התחלתי לעקוב! אלה {len(new_jobs)} משרות הסטודנט הרלוונטיות שפתוחות כרגע:"
        else:
            header = f"🆕 {len(new_jobs)} משרות סטודנט חדשות:"
        telegram(cfg, header + "\n\n" + "\n".join(fmt_job(j) for j in new_jobs))
    elif first_run:
        telegram(cfg, "🔎 התחלתי לעקוב. כרגע אין משרות סטודנט רלוונטיות פתוחות - אעדכן כשתעלה חדשה.")

    state["initialized"] = True
    state["last_run_day"] = now.strftime("%Y-%m-%d")  # שינוי יומי שומר את התזמון ב-GitHub פעיל
    save_json(SEEN_PATH, state)
    log(f"done: relevant={total_relevant} new={len(new_jobs)}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--setup-telegram"] and len(args) > 1:
        setup_telegram(args[1])
    else:
        run(test="--test" in args, force="--force" in args)
