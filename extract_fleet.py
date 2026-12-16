import os
import json
from datetime import datetime, date
import win32com.client as win32


SOURCE = "اخر تحديث لقاعدة البيانات المعدات.xlsm"


excel = win32.DispatchEx("Excel.Application")
excel.Visible = False
excel.DisplayAlerts = False

try:
    workbook = excel.Workbooks.Open(os.path.abspath(SOURCE), ReadOnly=True)
    sheet_name = "====== Fleet ======="
    sheet = workbook.Worksheets(sheet_name)
    values = sheet.UsedRange.Value
    if not isinstance(values, tuple):
        values = ((values,),)
    source_rows = [
        row if isinstance(row, tuple) else (row,)
        for row in values
    ]
    header_index = next(
        (index for index, row in enumerate(source_rows) if "Equipment Code" in row),
        None,
    )
    if header_index is None:
        raise ValueError(f"لم يُعثر على صف العناوين في الشيت {sheet_name}.")

    fields = [
        "Equipment Name",
        "Equipment Type",
        "Equipment Model",
        "License No.",
        "Equipment Code",
        "Plant Type",
        "Project Name",
        "Status",
    ]
    headers = source_rows[header_index]
    indexes = [headers.index(field) for field in fields]
    extracted = {
        sheet_name: [
            fields,
            *[
                [
                    "" if index >= len(row) or row[index] is None else row[index]
                    for index in indexes
                ]
                for row in source_rows[header_index + 1 :]
            ],
        ]
    }
    with open("fleet_data.json", "w", encoding="utf-8") as output:
        json.dump(
            extracted,
            output,
            ensure_ascii=False,
            indent=2,
            default=lambda value: value.isoformat() if isinstance(value, (datetime, date)) else str(value),
        )
    workbook.Close(False)
finally:
    excel.Quit()
