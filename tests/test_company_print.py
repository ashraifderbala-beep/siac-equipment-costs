import unittest
from io import BytesIO

from openpyxl import load_workbook

from company_print import TEMPLATE_PATH, build_company_form


EQUIPMENT = {
    "equipment_code": "EQ-TEST-01",
    "name": "معدة اختبار",
    "license_no": "ABC-123",
    "project_name": "مشروع اختبار",
    "plant_type": "معدات ثقيلة",
}


def workbook_for(form_type, records, month="2026-03"):
    data = build_company_form(form_type, month, EQUIPMENT, records)
    return load_workbook(BytesIO(data), data_only=False)


class CompanyPrintTests(unittest.TestCase):
    def test_bundled_template_and_download_have_no_external_workbook_links(self):
        source = load_workbook(TEMPLATE_PATH, data_only=False)
        self.assertEqual(source._external_links, [])
        self.assertFalse(source.properties.creator)
        self.assertFalse(source.properties.title)

        downloaded = workbook_for("سولار-بنزين", [])
        self.assertEqual(downloaded._external_links, [])

    def test_fuel_form_values_and_original_page_setup(self):
        workbook = workbook_for(
            "سولار-بنزين",
            [
                {
                    "date": "2026-03-01",
                    "liters": 100,
                    "meter_reading": 1200,
                    "source": "المخزن",
                    "issue_no": "=1+1",
                    "supplied_by": "مستخدم اختبار",
                },
                {
                    "date": "2026-03-02",
                    "liters": 50,
                    "meter_reading": 1300,
                    "source": "كارت توتال",
                    "issue_no": "FUEL-2",
                },
            ],
        )
        sheet = workbook.active
        self.assertEqual(sheet["C3"].value, "مشروع اختبار")
        self.assertEqual(sheet["D4"].value, 2026)
        self.assertEqual(sheet["E4"].value, "مارس")
        self.assertEqual(sheet["K4"].value, 1200)
        self.assertEqual(sheet["J4"].value, 1300)
        self.assertEqual(sheet["E38"].value, 100)
        self.assertEqual(sheet["G38"].value, 150)
        self.assertAlmostEqual(sheet["G45"].value, 100 / 150)
        self.assertEqual(sheet["D7"].data_type, "s")
        self.assertEqual(sheet.print_area, "'سولار-بنزين'!$A$1:$I$42")
        self.assertEqual(sheet.page_setup.orientation, "landscape")

    def test_oil_totals_and_additional_print_pages(self):
        records = [
            {
                "date": "2026-03-01",
                "item_type": "زيت ديزل 20W50",
                "purpose": "تزويد",
                "maintenance_type": "A1",
                "source": "المخزن",
                "issue_no": f"OIL-{index}",
                "quantity": 2,
                "unit_price": 50,
                "total": 100,
            }
            for index in range(20)
        ]
        workbook = workbook_for("استهلاكات الزيوت", records)
        self.assertEqual(workbook.sheetnames, ["استهلاكات الزيوت", "استهلاكات الزيوت 2"])
        first, second = workbook.worksheets
        self.assertEqual(first["H24"].value, 1800)
        self.assertEqual(first["R6"].value, 36)
        self.assertEqual(second["H24"].value, 200)
        self.assertEqual(second["J24"].value, 4)
        self.assertEqual(second["G6"].value, "OIL-18")
        self.assertEqual(second.print_area, "'استهلاكات الزيوت 2'!$A$1:$M$28")
        self.assertEqual(second.page_setup.orientation, "landscape")

    def test_parts_totals_and_operating_rates(self):
        parts = workbook_for(
            "قطع غيار",
            [
                {
                    "date": "2026-03-03",
                    "description": "فلتر",
                    "source": "المخزن",
                    "issue_no": "PART-1",
                    "quantity": 2,
                    "unit_price": 75,
                    "parts_cost": 150,
                    "external_repair": 20,
                }
            ],
        ).active
        self.assertEqual(parts["D7"].value, "ABC-123")
        self.assertEqual(parts["I7"].value, "EQ-TEST-01")
        self.assertEqual(parts["E11"].value, 150)
        self.assertEqual(parts["D35"].value, 20)
        self.assertEqual(parts["E35"].value, 150)
        self.assertEqual(parts.page_setup.orientation, "portrait")

        operating = workbook_for(
            "كارت تشغيل",
            [
                {
                    "date": "2026-03-04",
                    "total_hours": 8,
                    "working_hours": 6,
                    "repair_hours": 1,
                    "standby_hours": 1,
                    "overtime_hours": 2,
                    "location": "موقع اختبار",
                    "maintenance_items": "فحص",
                }
            ],
        ).active
        self.assertEqual(operating["C8"].value, 2)
        self.assertEqual(operating["D8"].value, 1)
        self.assertEqual(operating["F39"].value, 6)
        self.assertAlmostEqual(operating["G43"].value, 7 / 8)
        self.assertAlmostEqual(operating["G45"].value, 6 / 8)
        self.assertEqual(operating.page_setup.orientation, "portrait")

    def test_rejects_invalid_month(self):
        for month in ("2026-13", "2026-3"):
            with self.subTest(month=month):
                with self.assertRaisesRegex(ValueError, "YYYY-MM"):
                    build_company_form("سولار-بنزين", month, EQUIPMENT, [])


if __name__ == "__main__":
    unittest.main()
