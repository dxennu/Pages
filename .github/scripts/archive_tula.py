"""Archive completed months from the public Tula station monitor."""
import json
import time
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from update_tula import FIELDS, SOURCE, STATION, fetch_month


ARCHIVE = Path(__file__).resolve().parents[2] / "tula-archive"
YEARS_BACK = 50


def save_month(path, month, first_year, checked_through, years):
    # One line per year keeps the data files compact and later commits readable.
    entries = []
    for year, rows in sorted(years.items()):
        values = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        entries.append(f'    "{year}": {values}')
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
        out.write(f'{{\n  "station": "{STATION}",\n  "month": {month},\n')
        out.write(f'  "source": "{SOURCE}?id={STATION}",\n')
        out.write(f'  "checkedFrom": {first_year},\n  "checkedThrough": {checked_through},\n  "years": {{\n')
        out.write(",\n".join(entries))
        out.write("\n  }\n}\n")
    temporary = Path(out.name)
    temporary.chmod(0o644)
    temporary.replace(path)


def update_archive(today, folder=ARCHIVE):
    folder.mkdir(exist_ok=True, parents=True)
    first_year = today.year - YEARS_BACK
    last_year = today.year - 1
    for offset in range(12):
        month = (today.month - 1 + offset) % 12 + 1
        path = folder / f"{month:02}.json"
        years = {}
        checked = first_year - 1
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved["station"] != STATION or saved["month"] != month:
                raise ValueError(f"Unexpected station or month in {path}")
            if saved["checkedFrom"] <= first_year:
                checked = max(checked, saved["checkedThrough"])
                years = {y: rows for y, rows in saved["years"].items() if first_year <= int(y) <= last_year}
        for year in range(checked + 1, last_year + 1):
            data = fetch_month(year, month, current_fallback=False)
            rows = [{field: day[field] for field in FIELDS} for day in data["days"]]
            if all(all(value is not None for value in row.values()) for row in rows):
                years[str(year)] = rows
            elif year == last_year and month == 12 and today.month == 1:
                # The last observation of December can arrive after the first January poll.
                # Leave this month pending so the next successful poll can pick it up.
                continue
            # Only a successfully read and validated table advances the checkpoint.
            save_month(path, month, first_year, year, years)
            time.sleep(0.35)


if __name__ == "__main__":
    update_archive(datetime.now(ZoneInfo("Europe/Moscow")).date())
