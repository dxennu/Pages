"""Publish the current month's public observations and daily records for Tula."""
import calendar
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from lxml import html


STATION = "27719"
SOURCE = "https://www.pogodaiklimat.ru/monitor.php"
DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "tula.json"
FIELDS = ("min", "mean", "max", "anomaly", "precip")
NUMBER = r"[+-]?\d+(?:[.,]\d+)?"


def clean(element):
    return " ".join(element.text_content().split()).replace("−", "-")


def observation(value, field):
    if value in ("", "-", "—", "–"):
        return None
    if field == "precip" and value.lower().rstrip(".") in ("сл", "следы"):
        return "trace"
    if not re.fullmatch(NUMBER, value):
        raise ValueError(f"Unknown observation for {field}: {value!r}")
    return float(value.replace(",", "."))


def records(document, panel_id, day_numbers):
    labels, values = document.get_element_by_id(panel_id).xpath(".//ul")
    dates = [int(clean(item).split()[0]) for item in labels.xpath("./li")]
    items = values.xpath("./li")
    if dates != day_numbers or len(items) != len(dates):
        raise ValueError(f"Record dates do not match the month in {panel_id}")
    result = []
    for item in items:
        value = clean(item)
        match = re.fullmatch(rf"({NUMBER})\s*\((\d{{4}}(?:\s*[,;/]\s*\d{{4}})*)\)", value)
        if not match:
            raise ValueError(f"Unknown daily record: {value!r}")
        result.append({"value": float(match[1].replace(",", ".")), "year": match[2]})
    return result


def parse_month(source_html, year, month):
    doc = html.fromstring(source_html)
    form, = doc.xpath('//form[.//input[@name="id" and @value="27719"]][.//select[@name="month"]]')
    for name, value in (("year", year), ("month", month)):
        if form.xpath(f'.//select[@name="{name}"]/option[@selected]/@value') != [str(value)]:
            raise ValueError("Source returned a different month")
    heading, = doc.xpath("//h1")
    if "в Туле" not in clean(heading):
        raise ValueError("Unexpected station")
    table, = doc.find_class("climate-table-wrap")
    rows = table.xpath(".//tr")
    columns = [clean(cell) for cell in rows[1].xpath("./td | ./th")]
    if columns != ["Минимум", "Средняя", "Максимум", "Отклонение от нормы"]:
        raise ValueError(f"Unexpected temperature columns: {columns}")

    day_numbers = list(range(1, calendar.monthrange(year, month)[1] + 1))
    lows = records(doc, "profile2", day_numbers)
    highs = records(doc, "home2", day_numbers)
    if len(rows[2:]) != len(day_numbers):
        raise ValueError("Incomplete observation table")
    days = []
    for num, row, low, high in zip(day_numbers, rows[2:], lows, highs):
        cells = [clean(cell) for cell in row.xpath("./td")]
        if len(cells) != 6 or cells[0] != str(num) or low["value"] > high["value"]:
            raise ValueError(f"Unexpected data for day {num}")
        day = {f: observation(v, f) for f, v in zip(FIELDS, cells[1:])}
        days.append({**day, "recordLow": low, "recordHigh": high})
    return {"station": STATION, "month": f"{year:04}-{month:02}", "days": days}


def latest_day(data):
    return max((day for day, row in enumerate(data["days"], 1)
                if any(row[key] is not None for key in FIELDS)), default=0)


def save(data, path):
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        old.pop("updatedAt", None)
        if data == old:
            print("No changes to the published data.")
            return
        if old["month"] > data["month"] or (
            old["month"] == data["month"] and latest_day(data) < latest_day(old)
        ):
            raise ValueError("Source appears older than the published data")
    snapshot = {**data, "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    print(f'{data["month"]}: observations through day {latest_day(data)}, records for {len(data["days"])} days.')


if __name__ == "__main__":
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    query = urlencode({"id": STATION, "month": today.month, "year": today.year})
    request = Request(f"{SOURCE}?{query}", headers={"User-Agent": "TulaClimateMonitor/1.0 (+https://dxennu.github.io/Pages/climate-monitor.html)"})
    with urlopen(request, timeout=40) as response:
        page = response.read().decode(response.headers.get_content_charset() or "utf-8")
    save(parse_month(page, today.year, today.month), DATA_FILE)
