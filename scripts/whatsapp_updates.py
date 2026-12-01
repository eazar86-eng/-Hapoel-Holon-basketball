#!/usr/bin/env python3
"""Private opt-in WhatsApp updates for the Hapoel Holon Avi team website."""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

SITE = "https://eazar86-eng.github.io/-Hapoel-Holon-basketball/"
WATCH = {
 "schedule-data.json": ("לוח האימונים", "week-16.html"),
 "league-data.json": ("משחקים ותוצאות", "league.html"),
 "week-16.html": ("לו״ז השבוע", "week-16.html"),
 "games.html": ("לוח משחקים", "games.html"),
 "table-duty.html": ("תורנות מזכירות", "table-duty.html"),
 "messages.html": ("הודעות הקבוצה", "messages.html"),
 "team-data.json": ("נתוני הקבוצה", "team.html"),
 "stats.html": ("סטטיסטיקה", "stats.html"),
 "attendance.html": ("נוכחות", "attendance.html"),
 "birthdays.html": ("ימי הולדת", "birthdays.html"),
 "dress-code.html": ("קוד לבוש", "dress-code.html")
}
ROLES = {"manager", "captain", "coach", "parent_rep"}


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True,
                          encoding="utf-8", text=True).stdout


def document(ref, path):
    try:
        return json.loads(git("show", ref + ":" + path))
    except (subprocess.CalledProcessError, ValueError):
        return {}


def event_text(x):
    return " ".join(str(x.get(k, "")) for k in
                    ["date", "start", "end", "type", "place"]).strip()


def compare_schedule(old, new):
    a = {event_text(x) for x in document(old, "schedule-data.json").get("events", [])}
    b = {event_text(x) for x in document(new, "schedule-data.json").get("events", [])}
    return (["אירוע בלו״ז: " + x for x in sorted(b - a)[:3]] +
            ["בוטל או שונה: " + x for x in sorted(a - b)[:2]])


def compare_league(old, new):
    a = document(old, "league-data.json").get("officialFixtures", [])
    b = document(new, "league-data.json").get("officialFixtures", [])
    old_games = {str(x.get("gameCode")): x for x in a if x.get("gameCode")}
    new_games = {str(x.get("gameCode")): x for x in b if x.get("gameCode")}
    fields = ("date", "time", "venue", "home", "away", "status", "homeScore", "awayScore")
    notes = []
    for code, game in new_games.items():
        before = old_games.get(code)
        if before is None or any(game.get(k) != before.get(k) for k in fields):
            title = str(game.get("home", "")) + " מול " + str(game.get("away", ""))
            when = str(game.get("date", "")) + " " + str(game.get("time", ""))
            venue = str(game.get("venue", ""))
            result = str(game.get("status", ""))
            notes.append("עדכון משחק: " + " ".join([title, when, venue, result]).strip())
    for code in set(old_games) - set(new_games):
        notes.append("משחק הוסר מהלוח: " + code)
    return notes[:5]


def change_summary(before, after):
    changed = set(git("diff", "--name-only", before, after, "--").splitlines())
    relevant = sorted(set(WATCH) & changed)
    if not relevant:
        return None
    notes = []
    if "schedule-data.json" in relevant:
        notes.extend(compare_schedule(before, after))
    if "league-data.json" in relevant:
        notes.extend(compare_league(before, after))
    generic = [x for x in relevant if x not in ("schedule-data.json", "league-data.json")]
    if "schedule-data.json" in relevant and "week-16.html" in generic:
        generic.remove("week-16.html")
    notes.extend("עודכן: " + WATCH[p][0] for p in generic)
    if not notes:
        return None
    summary = " | ".join(notes[:5])
    if len(notes) > 5:
        summary += " | ועוד " + str(len(notes) - 5) + " שינויים"
    summary = re.sub(r"\s+", " ", summary).strip()[:700]
    first = "schedule-data.json" if "schedule-data.json" in relevant else (
        "league-data.json" if "league-data.json" in relevant else relevant[0])
    return summary, SITE + WATCH[first][1]


def validated_recipients(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != ROLES:
        raise ValueError("Four recipient roles required")
    phones = {}
    for role, phone in data.items():
        if not isinstance(phone, str):
            raise ValueError("Invalid phone for role " + role)
        digits = re.sub(r"[\s()+-]", "", phone)
        if not re.fullmatch(r"[1-9]\d{7,14}", digits):
            raise ValueError("Not a valid international phone for " + role)
        phones[role] = digits
    if len(set(phones.values())) != 4:
        raise ValueError("Recipient numbers must be unique")
    return phones


def send(recipient, summary, link, token, sender_id, template, version):
    payload = {"messaging_product": "whatsapp", "to": recipient,
               "type": "template", "template": {
                 "name": template, "language": {"code": "he"},
                 "components": [{"type": "body", "parameters": [
                    {"type": "text", "text": summary},
                    {"type": "text", "text": link}]}]}}
    req = urllib.request.Request(
        "https://graph.facebook.com/" + version + "/" + sender_id + "/messages",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("messages"):
        raise ValueError("API did not return a message ID")


def report(s):
    print(s, flush=True)
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(s + "\n\n")


def main():
    if os.getenv("GITHUB_EVENT_NAME") != "push":
        report("DRY RUN. Manual workflow does not send WhatsApp messages.")
        return 0
    before = os.getenv("GITHUB_BEFORE", "")
    after = os.getenv("GITHUB_SHA", "")
    if (not re.fullmatch(r"[0-9a-f]{40}", before) or before == "0" * 40 or
            not re.fullmatch(r"[0-9a-f]{40}", after)):
        report("Skipped: invalid commit comparison")
        return 0
    update = change_summary(before, after)
    if not update:
        report("No meaningful updates detected; nothing to send")
        return 0
    message, link = update
    report("Update detected: " + message + " / " + link)
    if (os.getenv("WA_NOTIFICATIONS_ENABLED", "").lower() != "true" or
            os.getenv("WA_OPT_IN_CONFIRMED", "").lower() != "true"):
        report("NOT SENT. Notifications disabled or opt-in not confirmed.")
        return 0
    token = os.getenv("WA_CLOUD_ACCESS_TOKEN", "")
    sender_id = os.getenv("WA_PHONE_NUMBER_ID", "")
    recipient_data = os.getenv("WA_RECIPIENTS_JSON", "")
    template = os.getenv("WA_TEMPLATE_NAME", "")
    version = os.getenv("WA_GRAPH_VERSION", "v27.0")
    if not all((token, sender_id, recipient_data, template)):
        report("NOT SENT. Missing Meta credentials, recipients or approved template.")
        return 0
    if not sender_id.isdigit() or not re.fullmatch(r"v\d+\.\d+", version):
        report("NOT SENT. Invalid Meta configuration.")
        return 1
    if not re.fullmatch(r"[a-z0-9_]{3,512}", template):
        report("NOT SENT. Invalid template name.")
        return 1
    try:
        recipients = validated_recipients(recipient_data)
    except (ValueError, json.JSONDecodeError) as ex:
        report("NOT SENT. Recipient configuration error: " + str(ex))
        return 1
    failed = 0
    for role, phone in recipients.items():
        try:
            send(phone, message, link, token, sender_id, template, version)
            report("Meta accepted the notification for role: " + role)
        except (urllib.error.URLError, ValueError):
            report("Send failed for role " + role + ". Check Meta template and access.")
            failed += 1
    report(str(4-failed) + " / 4 submissions accepted by Meta; delivery not confirmed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
