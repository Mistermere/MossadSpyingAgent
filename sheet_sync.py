"""Sends one item to the Google Sheet through your own Apps Script web app (see sheet_script.gs)."""
import json
import os
import re
import urllib.request
from datetime import date

# The web app address is kept outside the repo: anyone who has it can add rows to the sheet.
URL_FILE = os.path.join(os.path.expanduser("~"), "tabwise_sheet_url.txt")


def parse_price(text):
    """Turns '2,30', '€2.30' or '1.250,50' into a float. Raises ValueError if unclear."""
    s = text.strip().replace("€", "").replace("$", "").replace(" ", "")
    if re.fullmatch(r"\d+([.,]\d{1,2})?", s):
        return float(s.replace(",", "."))
    if re.fullmatch(r"\d{1,3}(\.\d{3})+,\d{1,2}", s):
        return float(s.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}(,\d{3})+\.\d{1,2}", s):
        return float(s.replace(",", ""))
    raise ValueError(f"Unclear price: {text!r}")


def send_item(name, site_price, expected_price):
    """Appends a row. Raises RuntimeError with a short message if it could not be confirmed."""
    try:
        with open(URL_FILE, encoding="utf-8-sig") as f:
            url = f.read().strip()
    except OSError:
        raise RuntimeError("Sheet URL file missing")
    if not url.startswith("https://script.google.com/"):
        raise RuntimeError("Bad URL in sheet file")
    data = json.dumps({"name": name, "site": site_price, "expected": expected_price,
                       "date": date.today().isoformat()}).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            reply = json.loads(response.read().decode("utf-8"))
        ok, row = reply["ok"], reply.get("row")
    except Exception:
        raise RuntimeError("No reply, check the sheet")
    if not ok:
        raise RuntimeError("The sheet refused it")
    return row
