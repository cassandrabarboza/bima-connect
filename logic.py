"""Deterministic workflow logic. The LLM only writes/translates text; everything that
protects policy data (validation, approval gating, SMS maths, delivery) lives here."""
import math
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pandas as pd

MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
LANGS = ["English", "Hindi", "Tamil"]
KNOWN = {"name", "pol", "premium", "due", "policy_type"}

TEMPLATES = {
    "new": {
        "New Policyholder Welcome Message": "Hello {name} 🎉 Welcome to the family! Your {policy_type} policy {pol} is now active. Your first premium of {premium} is due on {due}. We're always here for you 😊",
        "Policy Update Notification": "Dear {name}, your {policy_type} policy {pol} has been updated successfully ✅ Your premium of {premium} remains due on {due}. Please check your registered email for the details.",
    },
    "premium": {
        "Premium Due Reminder": "Dear {name} 👋 A friendly reminder that the premium of {premium} for your {policy_type} policy {pol} is due on {due}. Please pay on time to keep your cover active 🛡️",
    },
}

# Demo mode only (no API key): predefined messages for the saved drafts.
DEMO = {
    "New Policyholder Welcome Message": {
        "Hindi": "नमस्ते {name} 🎉 हमारे परिवार में आपका स्वागत है! आपकी {policy_type} पॉलिसी {pol} अब सक्रिय है। आपका पहला प्रीमियम {premium} {due} को देय है। हम हमेशा आपके साथ हैं 😊",
        "Tamil": "வணக்கம் {name} 🎉 எங்கள் குடும்பத்திற்கு உங்களை வரவேற்கிறோம்! உங்கள் {policy_type} பாலிசி {pol} இப்போது செயலில் உள்ளது. உங்கள் முதல் பிரீமியம் {premium} {due} அன்று செலுத்த வேண்டும். நாங்கள் எப்போதும் உங்களுடன் இருக்கிறோம் 😊",
    },
    "Policy Update Notification": {
        "Hindi": "प्रिय {name}, आपकी {policy_type} पॉलिसी {pol} सफलतापूर्वक अपडेट कर दी गई है ✅ आपका प्रीमियम {premium} {due} को देय रहेगा। विवरण के लिए कृपया अपना पंजीकृत ईमेल देखें।",
        "Tamil": "அன்பான {name}, உங்கள் {policy_type} பாலிசி {pol} வெற்றிகரமாக புதுப்பிக்கப்பட்டது ✅ உங்கள் பிரீமியம் {premium} {due} அன்று செலுத்த வேண்டியதாகவே இருக்கும். விவரங்களுக்கு உங்கள் பதிவு செய்யப்பட்ட மின்னஞ்சலைப் பார்க்கவும்.",
    },
    "Premium Due Reminder": {
        "Hindi": "प्रिय {name} 👋 आपकी {policy_type} पॉलिसी {pol} का प्रीमियम {premium} {due} को देय है। कृपया समय पर भुगतान करें ताकि आपका बीमा कवर चालू रहे 🛡️",
        "Tamil": "அன்பான {name} 👋 உங்கள் {policy_type} பாலிசி {pol}-க்கான பிரீமியம் {premium} {due} அன்று செலுத்த வேண்டும். உங்கள் காப்பீடு தொடர்ந்து செயலில் இருக்க, தயவுசெய்து சரியான நேரத்தில் செலுத்துங்கள் 🛡️",
    },
}

SYSTEM = (
    "You are a professional insurance-communications translator. Translate the SMS the user sends "
    "into the requested language so that it reads natural, polite and warm, the way a fluent native "
    "customer-service professional would write it - never word for word. Use a respectful register "
    "(Hindi: 'आप'; Tamil: respectful forms). Rules: keep every emoji exactly as it is; copy policy numbers, "
    "amounts (e.g. Rs. 62,230), dates, phone numbers and IDs exactly as given using Western digits 0-9; "
    "write the customer's name in the target script; never add, remove or change any fact, promise or "
    "amount; keep it concise for SMS. Output only the final message, with no quotes or commentary."
)


# ------------------------------------------------------------------ data
def load_customers(path):
    df = pd.read_csv(path, dtype={"Phone Number": str})
    for c in ["Join Date", "Policy End Date", "Premium Due Date"]:
        df[c] = pd.to_datetime(df[c])
    return df


def fmt_inr(n):
    s = str(int(n))
    if len(s) > 3:
        s = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", s[:-3]) + "," + s[-3:]
    return f"Rs. {s}"


def fmt_date(d):
    d = pd.Timestamp(d)
    return f"{d.day} {d:%b %Y}"


def values_for(row):
    return {"name": row["Customer Name"], "pol": row["Policy Number"],
            "premium": fmt_inr(row["Policy Premium (INR)"]),
            "due": fmt_date(row["Premium Due Date"]), "policy_type": row["Policy Type"]}


def fill(text, values):
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), m.group(0))), text)


def unknown_placeholders(text):
    return sorted(set(re.findall(r"\{(\w+)\}", text)) - KNOWN)


# ------------------------------------------------------------------ SMS estimate
_GSM = ("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")
_EXT = "^{}\\[~]|€"


def sms_info(text):
    """Estimate only: real operators/handsets may differ slightly."""
    if not text:
        return {"chars": 0, "encoding": "-", "units": 0, "segments": 0}
    if all(c in _GSM or c in _EXT for c in text):
        units = sum(2 if c in _EXT else 1 for c in text)
        segs = 1 if units <= 160 else math.ceil(units / 153)
        enc = "GSM-7"
    else:
        units = sum(2 if ord(c) > 0xFFFF else 1 for c in text)  # UTF-16 code units
        segs = 1 if units <= 70 else math.ceil(units / 67)
        enc = "Unicode (UCS-2)"
    return {"chars": len(text), "encoding": enc, "units": units, "segments": segs}


# ------------------------------------------------------------------ validation
_NUM = r"[0-9](?:[0-9,./]*[0-9])?"


def _emojis(t):
    return {c for c in t if ord(c) > 0x1F000 or 0x2600 <= ord(c) <= 0x27BF}


def validate(text, values, lang, source):
    issues, warns = [], []
    if not text.strip():
        issues.append("Message is empty")
    left = re.findall(r"\{\w+\}", text)
    if left:
        issues.append(f"Unresolved placeholders: {', '.join(left)}")
    used = {k for k, v in values.items() if v in source}  # protected values this message carries
    for key, label in (("pol", "Policy number"), ("premium", "Premium amount")):
        if key in used and values[key] not in text:
            issues.append(f"{label} '{values[key]}' missing or altered")
    if "due" in used and values["due"] not in text:
        d = values["due"].split()
        if d[0] in re.findall(_NUM, text) and d[2] in text:
            warns.append("Due date re-formatted; day and year retained - please verify")
        else:
            issues.append(f"Due date '{values['due']}' missing or altered")
    if lang == "English":
        for key, label in (("name", "Customer name"), ("policy_type", "Policy type")):
            if key in used and values[key] not in text:
                issues.append(f"{label} '{values[key]}' missing or altered")
    elif "name" in used and values["name"] not in text:
        warns.append("Name is in native script - please verify the transliteration")
    extra = set(re.findall(_NUM, text)) - set(re.findall(_NUM, source))
    if extra:
        issues.append(f"Numbers not in the source message: {', '.join(sorted(extra))}")
    if _emojis(source) - _emojis(text):
        warns.append("An emoji from the original is missing")
    status = "Failed" if issues else ("Passed with warnings" if warns else "Passed")
    return {"status": status, "issues": issues, "warnings": warns}


# ------------------------------------------------------------------ translation agent
def _llm(client, source, lang, feedback=""):
    prompt = f"Translate this SMS into {lang}:\n\n{source}"
    if feedback:
        prompt += f"\n\nYour previous attempt had these problems, fix them: {feedback}"
    r = client.messages.create(model=MODEL, max_tokens=700, system=SYSTEM,
                               messages=[{"role": "user", "content": prompt}])
    return r.content[0].text.strip()


def translate(client, source, values, lang, template_name=None):
    """Returns (text, extra_issues). English passes through; Hindi/Tamil use the LLM live."""
    if lang == "English":
        return source, []
    if client is None:  # demo mode
        if template_name in DEMO:
            return fill(DEMO[template_name][lang], values), []
        return source, ["Demo mode: custom messages need an API key for live translation"]
    text = _llm(client, source, lang)
    check = validate(text, values, lang, source)
    if check["status"] == "Failed":  # one controlled retry with the validator's feedback
        retry = _llm(client, source, lang, "; ".join(check["issues"]))
        if len(validate(retry, values, lang, source)["issues"]) <= len(check["issues"]):
            text = retry
    return text, []


def build_message(client, tmpl_text, template_name, row, mtype):
    values = values_for(row)
    source = fill(tmpl_text, values)
    lang = row["Preferred Language"]
    text, extra = translate(client, source, values, lang, template_name)
    return {"cust_id": row["Customer ID"], "name": row["Customer Name"], "pol": row["Policy Number"],
            "lang": lang, "phone": row["Phone Number"], "mtype": mtype, "values": values,
            "source": source, "translated": text, "extra": extra, "decision": "pending",
            "approved_text": None, "sched_date": None, "sched_time": None}


def build_all(client, tmpl_text, template_name, rows, mtype, workers=8):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(lambda r: build_message(client, tmpl_text, template_name, r, mtype), rows))


def check(m, text=None):
    text = m["translated"] if text is None else text
    v = validate(text, m["values"], m["lang"], m["source"])
    if m["extra"]:
        v["issues"] = m["extra"] + v["issues"]
        v["status"] = "Failed"
    return v


# ------------------------------------------------------------------ send gate + delivery
def eligible(m):
    """The only path to sending: approved, unchanged since approval, validated, scheduled."""
    return (m["decision"] == "approved" and m["approved_text"] == m["translated"]
            and check(m)["status"] != "Failed" and m["sched_date"] is not None and m["sched_time"] is not None)


def simulate_delivery(m, sched, now):
    if sched > now:
        return "Pending", ""
    if not re.fullmatch(r"\+91 [6-9]\d{4} \d{5}", m["phone"]):
        return "Failed", "Invalid Phone Number"
    r = random.Random(f"{m['pol']}{sched}").random()
    if r < 0.05:
        return "Failed", "Network Failure"
    if r < 0.08:
        return "Failed", "Recipient Unavailable"
    if r < 0.10:
        return "Failed", "Simulated Delivery Failure"
    return "Delivered", ""
