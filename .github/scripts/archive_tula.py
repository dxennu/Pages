"""Archive completed months from the public Tula station monitor."""
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from update_tula import FIELDS, SOURCE, STATION, fetch_month


ARCHIVE = Path(__file__).resolve().parents[2] / "data" / "tula-archive.json"
YEARS_BACK = 50
RECENT_YEARS = 3


def save_archive(path, checked, months, summaries, daily_normals):
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
        out.write(f'{{\n  "station": "{STATION}",\n')
        out.write(f'  "source": "{SOURCE}?id={STATION}",\n')
        out.write(f'  "checked": {json.dumps(checked, sort_keys=True)}')
        # One line per month, or per historical normal period (last year inclusive).
        for name, entries in (("months", months), ("summaries", summaries), ("dailyNormals", daily_normals)):
            out.write(f',\n  "{name}": {{\n')
            for index, (key, value) in enumerate(sorted(entries.items())):
                if index:
                    out.write(",\n")
                out.write(f'    {json.dumps(key)}: ')
                json.dump(value, out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            out.write("\n  }")
        out.write("\n}\n")
    temporary = Path(out.name)
    temporary.chmod(0o644)
    temporary.replace(path)


def update_archive(today, path=ARCHIVE):
    path.parent.mkdir(exist_ok=True, parents=True)
    first_year = today.year - YEARS_BACK
    previous = today.replace(day=1) - timedelta(days=1)
    last_period = previous.strftime("%Y-%m")
    checked, months, summaries, daily_normals = {}, {}, {}, {}
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["station"] != STATION:
            raise ValueError(f"Unexpected station in {path}")
        checked = saved["checked"]
        months = {period: rows for period, rows in saved["months"].items()
                  if f"{first_year}-01" <= period <= last_period}
        summaries = {period: row for period, row in saved.get("summaries", {}).items() if period in months}
        daily_normals = saved.get("dailyNormals", {})
    for offset in range(12):
        month = (previous.month - 1 - offset) % 12 + 1
        last_year = today.year if month < today.month else today.year - 1
        key = f"{month:02}"
        next_year = first_year
        covered = checked.get(key)
        if covered and covered["from"] <= first_year:
            next_year = max(first_year, covered["through"] + 1)
        for year in range(next_year, last_year + 1):
            data = fetch_month(year, month, current_fallback=False)
            rows = [{field: day[field] for field in FIELDS} for day in data["days"]]
            period = f"{year}-{key}"
            if all(all(value is not None for value in row.values()) for row in rows):
                months[period] = rows
                summaries[period] = data["summary"]
            elif period == last_period:
                # The last observation can arrive after the first poll of the new month.
                # Leave this month pending for the next successful poll.
                continue
            else:
                months.pop(period, None)
                summaries.pop(period, None)
            # Only a successfully read and validated table advances the checkpoint.
            checked[key] = {"from": first_year, "through": year}
            save_archive(path, checked, months, summaries, daily_normals)
            time.sleep(0.35)


def update_monthly(path, summaries):
    # Keep a separate, permanent series. Months without full daily tables
    # (1987-01 through 1990-09 and 1995-07) were sourced from the station's
    # https://www.pogodaiklimat.ru/history/27719.htm and use the pre-2001 normals.
    fields = ["tempMean", "tempNormal"]
    years = {}
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["station"] != STATION or saved["fields"] != fields:
            raise ValueError(f"Unexpected monthly archive in {path}")
        years = saved["years"]
    changed = False
    for period, summary in summaries.items():
        year, month = period.split("-")
        if int(year) < 1987 or any(summary.get(key) is None for key in fields):
            continue
        row = years.setdefault(year, [None] * 12)
        index = int(month) - 1
        pair = [summary[key] for key in fields]
        if row[index] != pair:
            row[index] = pair
            changed = True
    if changed:
        # One line per year keeps the download compact and the monthly diff small.
        rows = [f'    "{year}": ' + json.dumps(row, separators=(",", ":"), allow_nan=False)
                for year, row in sorted(years.items())]
        path.write_text(f'{{\n  "station": "{STATION}",\n  "fields": {json.dumps(fields)},\n'
                        '  "years": {\n' + ",\n".join(rows) + "\n  }\n}\n", encoding="utf-8")


def publish_bundles(today, path=ARCHIVE):
    """Keep the canonical archive intact. The browser only needs the selected bundles."""
    saved = json.loads(path.read_text(encoding="utf-8"))
    if saved["station"] != STATION:
        raise ValueError(f"Unexpected station in {path}")
    folder = path.with_suffix("")
    folder.mkdir(exist_ok=True)
    update_monthly(folder / "monthly.json", saved.get("summaries", {}))
    # 36 completed calendar months, even when the most recent table is still pending.
    start = f"{today.year - RECENT_YEARS}-{today.month:02}"
    years, recent, older = {}, [], {}
    for period in sorted(saved["months"]):
        year, month = period.split("-")
        years.setdefault(year, []).append(month)
        if period >= start:
            recent.append(period)
        else:
            older.setdefault(year, []).append(period)

    def write_bundle(name, periods, **metadata):
        # Send the column names once instead of repeating them for every observation.
        months = {p: [[row[key] for key in FIELDS] for row in saved["months"][p]] for p in periods}
        summaries = {p: saved["summaries"][p] for p in periods if p in saved.get("summaries", {})}
        bundle = {"station": STATION, "fields": FIELDS, **metadata, "months": months, "summaries": summaries}
        payload = json.dumps(bundle, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
        target = folder / f"{name}.json"
        if not target.exists() or target.read_text(encoding="utf-8") != payload:
            target.write_text(payload, encoding="utf-8")

    normals = saved.get("dailyNormals", {})
    for year, periods in older.items():
        end = next((limit for limit in sorted(normals) if year <= limit), None)
        write_bundle(year, periods, dailyNormals=normals.get(end))
    write_bundle("recent", recent, start=start, years=years)
    for target in folder.glob("[0-9][0-9][0-9][0-9].json"):
        if target.stem not in older:
            target.unlink()


if __name__ == "__main__":
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    update_archive(today)
    publish_bundles(today)
