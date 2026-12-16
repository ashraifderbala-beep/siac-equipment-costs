from datetime import date, datetime
from io import BytesIO
import os
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell


TEMPLATE_PATH = Path(
    os.environ.get(
        "COMPANY_PRINT_TEMPLATE",
        str(Path(__file__).with_name("company_print_templates_clean.xlsx")),
    )
).expanduser()
FORM_NAMES = {
    "سولار-بنزين": "سولار-بنزين",
    "استهلاكات الزيوت": "استهلاكات الزيوت",
    "قطع غيار": "قطع غيار",
    "كارت تشغيل": "كارت تشغيل",
}
ARABIC_MONTHS = (
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
)


def _month_values(month):
    if (
        not isinstance(month, str)
        or len(month) != 7
        or month[4] != "-"
        or not month[:4].isdigit()
        or not month[5:].isdigit()
    ):
        raise ValueError("أدخل الشهر بصيغة YYYY-MM، مثل 2026-03.")
    try:
        parsed = datetime.strptime(month, "%Y-%m")
    except (TypeError, ValueError) as exc:
        raise ValueError("أدخل الشهر بصيغة YYYY-MM، مثل 2026-03.") from exc
    return parsed.year, ARABIC_MONTHS[parsed.month - 1]


def _record_list(records):
    if hasattr(records, "to_dict"):
        return records.to_dict(orient="records")
    return [dict(record) if not isinstance(record, dict) else record for record in records]


def _number(value):
    return float(value or 0)


def _date_value(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    return datetime.fromisoformat(str(value))


def _clear_rows(ws, first_row, last_row, columns):
    for row in range(first_row, last_row + 1):
        for column in columns:
            cell = ws.cell(row, column)
            if not isinstance(cell, MergedCell):
                cell.value = None


def _set_total(ws, cell, value):
    ws[cell] = value if value else None


def _set_text(ws, row, column, value):
    cell = ws.cell(row, column)
    cell.value = "" if value is None else str(value)
    cell.data_type = "s"


def _fill_fuel(ws, year, month_name, equipment, records):
    first_row, last_row = 7, 37
    _set_text(ws, 3, 3, equipment["project_name"])
    _set_text(ws, 4, 2, equipment["name"])
    ws["D4"] = year
    _set_text(ws, 4, 5, month_name)
    _set_text(ws, 4, 7, equipment["equipment_code"])
    _clear_rows(ws, first_row, last_row, range(3, 10))

    readings = []
    total_liters = 0
    for index, record in enumerate(records):
        row = first_row + index
        meter = record.get("meter_reading")
        liters = _number(record.get("liters"))
        if meter is not None:
            readings.append(_number(meter))
        total_liters += liters
        _set_text(ws, row, 3, record.get("supplied_by"))
        _set_text(ws, row, 4, record.get("issue_no"))
        ws.cell(row, 5, meter)
        _set_text(ws, row, 6, record.get("source"))
        ws.cell(row, 7, liters)
        ws.cell(row, 8, _date_value(record["date"]))
        ws.cell(row, 9, index + 1)

    first_reading = next(
        (_number(record["meter_reading"]) for record in records
         if record.get("meter_reading") is not None),
        None,
    )
    last_reading = next(
        (_number(record["meter_reading"]) for record in reversed(records)
         if record.get("meter_reading") is not None),
        None,
    )
    distance = max(readings) - min(readings) if readings else 0
    ws["J4"] = last_reading
    ws["K4"] = first_reading
    _set_total(ws, "E38", distance)
    _set_total(ws, "G38", total_liters)
    _set_total(ws, "G45", distance / total_liters if total_liters else 0)


def _fill_oils(ws, year, month_name, equipment, records):
    first_row, last_row = 6, 23
    ws["B3"] = year
    _set_text(ws, 3, 4, month_name)
    _set_text(ws, 3, 6, equipment["project_name"])
    _set_text(ws, 3, 11, equipment["equipment_code"])
    _clear_rows(ws, first_row, last_row, range(3, 14))

    total_cost = 0
    total_quantity = 0
    summaries = {}
    for index, record in enumerate(records):
        row = first_row + index
        quantity = _number(record.get("quantity"))
        unit_price = _number(record.get("unit_price"))
        total = _number(record.get("total"))
        if not total:
            total = quantity * unit_price
        total_cost += total
        total_quantity += quantity
        _set_text(ws, row, 3, record.get("supplied_by"))
        _set_text(ws, row, 4, record.get("maintenance_type"))
        _set_text(ws, row, 5, record.get("source"))
        _set_text(ws, row, 6, record.get("purpose"))
        _set_text(ws, row, 7, record.get("issue_no"))
        ws.cell(row, 8, total)
        ws.cell(row, 9, unit_price)
        ws.cell(row, 10, quantity)
        _set_text(ws, row, 11, record.get("item_type"))
        ws.cell(row, 12, _date_value(record["date"]))
        ws.cell(row, 13, index + 1)

        key = record.get("item_type") or ""
        purpose_totals = summaries.setdefault(key, {"تزويد": 0, "صيانة": 0})
        if record.get("purpose") in purpose_totals:
            purpose_totals[record["purpose"]] += quantity

    _set_total(ws, "H24", total_cost)
    _set_total(ws, "J24", total_quantity)
    for row in range(6, 19):
        item_type = ws.cell(row, 20).value
        totals = summaries.get(item_type, {})
        _set_total(ws, f"R{row}", totals.get("تزويد", 0))
        _set_total(ws, f"S{row}", totals.get("صيانة", 0))


def _fill_parts(ws, year, month_name, equipment, records):
    first_row, last_row = 11, 34
    ws["C5"] = year
    _set_text(ws, 5, 4, month_name)
    _set_text(ws, 5, 7, equipment["name"])
    _set_text(ws, 6, 8, equipment["project_name"])
    _set_text(ws, 7, 4, equipment["license_no"])
    _set_text(ws, 7, 9, equipment["equipment_code"])
    _clear_rows(ws, first_row, last_row, [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])

    total_parts = 0
    total_repair = 0
    total_quantity = 0
    for index, record in enumerate(records):
        row = first_row + index
        quantity = _number(record.get("quantity"))
        unit_price = _number(record.get("unit_price"))
        cost = _number(record.get("parts_cost")) or quantity * unit_price
        total_parts += cost
        total_repair += _number(record.get("external_repair"))
        total_quantity += quantity
        _set_text(ws, row, 2, record.get("source"))
        _set_text(ws, row, 3, record.get("issue_no"))
        ws.cell(row, 4, _number(record.get("external_repair")))
        ws.cell(row, 5, cost)
        ws.cell(row, 6, unit_price)
        ws.cell(row, 7, quantity)
        ws.cell(row, 8, _date_value(record["date"]))
        _set_text(ws, row, 9, record.get("description"))
        ws.cell(row, 12, index + 1)

    _set_total(ws, "D35", total_repair)
    _set_total(ws, "E35", total_parts)
    _set_total(ws, "G35", total_quantity)


def _fill_operating(ws, year, month_name, equipment, records):
    first_row, last_row = 8, 38
    ws["D3"] = year
    _set_text(ws, 3, 5, month_name)
    _set_text(ws, 4, 2, equipment["project_name"])
    _set_text(ws, 4, 5, equipment["equipment_code"])
    _set_text(ws, 4, 7, equipment["name"])
    _clear_rows(ws, first_row, last_row, range(2, 12))

    totals = {
        "overtime_hours": 0,
        "standby_hours": 0,
        "repair_hours": 0,
        "working_hours": 0,
        "total_hours": 0,
    }
    for index, record in enumerate(records):
        row = first_row + index
        for key in totals:
            totals[key] += _number(record.get(key))
        ws.cell(row, 3, _number(record.get("overtime_hours")))
        ws.cell(row, 4, _number(record.get("standby_hours")))
        ws.cell(row, 5, _number(record.get("repair_hours")))
        ws.cell(row, 6, _number(record.get("working_hours")))
        _set_text(ws, row, 7, record.get("maintenance_items"))
        _set_text(ws, row, 8, record.get("location"))
        ws.cell(row, 10, _number(record.get("total_hours")))
        ws.cell(row, 11, _date_value(record["date"]).day)

    _set_total(ws, "C39", totals["overtime_hours"])
    _set_total(ws, "D39", totals["standby_hours"])
    _set_total(ws, "E39", totals["repair_hours"])
    _set_total(ws, "F39", totals["working_hours"])
    _set_total(ws, "J39", totals["total_hours"])
    total_hours = totals["total_hours"]
    _set_total(
        ws,
        "G43",
        (total_hours - totals["repair_hours"]) / total_hours if total_hours else 0,
    )
    _set_total(
        ws,
        "G45",
        totals["working_hours"] / total_hours if total_hours else 0,
    )


def build_company_form(form_type, month, equipment, records):
    if form_type not in FORM_NAMES:
        raise ValueError(f"نوع نموذج غير معروف: {form_type}")
    if not TEMPLATE_PATH.is_file():
        raise FileNotFoundError(f"ملف قوالب الطباعة غير موجود: {TEMPLATE_PATH}")

    year, month_name = _month_values(month)
    records = _record_list(records)
    workbook = load_workbook(TEMPLATE_PATH, keep_links=False)
    sheet_name = FORM_NAMES[form_type]
    template_sheet = workbook[sheet_name]
    capacities = {
        "سولار-بنزين": 31,
        "استهلاكات الزيوت": 18,
        "قطع غيار": 24,
        "كارت تشغيل": 31,
    }
    capacity = capacities[form_type]
    pages = [records[index:index + capacity] for index in range(0, len(records), capacity)]
    if not pages:
        pages = [[]]

    worksheets = [template_sheet]
    print_area = str(template_sheet.print_area).split("!")[-1]
    for page_number in range(2, len(pages) + 1):
        worksheet_copy = workbook.copy_worksheet(template_sheet)
        worksheet_copy.title = f"{sheet_name} {page_number}"
        worksheet_copy.print_area = print_area
        worksheet_copy.print_title_rows = template_sheet.print_title_rows
        worksheet_copy.print_title_cols = template_sheet.print_title_cols
        worksheets.append(worksheet_copy)

    for other_sheet in list(workbook.worksheets):
        if other_sheet not in worksheets:
            workbook.remove(other_sheet)

    fillers = {
        "سولار-بنزين": _fill_fuel,
        "استهلاكات الزيوت": _fill_oils,
        "قطع غيار": _fill_parts,
        "كارت تشغيل": _fill_operating,
    }
    for worksheet, page_records in zip(worksheets, pages):
        fillers[form_type](worksheet, year, month_name, equipment, page_records)
    workbook.active = 0
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
