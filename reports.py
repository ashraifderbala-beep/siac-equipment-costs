import pandas as pd

from db import read_sql_query


def monthly_records(con, month, project_id=None):
    queries = {
        "الوقود": """
            SELECT f.id,f.equipment_id,f.project_id,f.date,p.name project_name,
                   e.equipment_code,e.name equipment_name,f.liters,f.meter_reading,
                   f.source,f.issue_no,f.supplied_by,f.status
            FROM fuel f
            JOIN equipment e ON e.id=f.equipment_id
            LEFT JOIN projects p ON p.id=f.project_id
            WHERE substr(f.date,1,7)=?
              AND (CAST(? AS BIGINT) IS NULL OR f.project_id=?)
              AND COALESCE(e.source,'')!='legacy'
            ORDER BY f.date,e.equipment_code,f.id
        """,
        "الزيوت": """
            SELECT o.equipment_id,o.project_id,o.date,p.name project_name,
                   e.equipment_code,e.name equipment_name,o.item_type,o.purpose,
                   o.maintenance_type,o.source,o.issue_no,o.quantity,o.unit_price,
                   o.total,o.status
            FROM oils o
            JOIN equipment e ON e.id=o.equipment_id
            LEFT JOIN projects p ON p.id=o.project_id
            WHERE substr(o.date,1,7)=?
              AND (CAST(? AS BIGINT) IS NULL OR o.project_id=?)
              AND COALESCE(e.source,'')!='legacy'
            ORDER BY o.date,e.equipment_code
        """,
        "قطع الغيار": """
            SELECT p.equipment_id,p.project_id,p.date,pr.name project_name,
                   e.equipment_code,e.name equipment_name,p.description,p.source,
                   p.issue_no,p.quantity,p.unit_price,p.parts_cost,p.external_repair,
                   p.status
            FROM parts p
            JOIN equipment e ON e.id=p.equipment_id
            LEFT JOIN projects pr ON pr.id=p.project_id
            WHERE substr(p.date,1,7)=?
              AND (CAST(? AS BIGINT) IS NULL OR p.project_id=?)
              AND COALESCE(e.source,'')!='legacy'
            ORDER BY p.date,e.equipment_code
        """,
        "كارت التشغيل": """
            SELECT c.equipment_id,c.project_id,c.date,p.name project_name,
                   e.equipment_code,e.name equipment_name,c.total_hours,
                   c.working_hours,c.repair_hours,c.standby_hours,c.overtime_hours,
                   c.location,c.maintenance_items,c.status
            FROM operating_cards c
            JOIN equipment e ON e.id=c.equipment_id
            LEFT JOIN projects p ON p.id=c.project_id
            WHERE substr(c.date,1,7)=?
              AND (CAST(? AS BIGINT) IS NULL OR c.project_id=?)
              AND COALESCE(e.source,'')!='legacy'
            ORDER BY c.date,e.equipment_code
        """,
    }
    return {
        category: read_sql_query(
            query, con, params=(month, project_id, project_id)
        )
        for category, query in queries.items()
    }


def monthly_summary(records):
    keys = [
        "equipment_id",
        "equipment_code",
        "equipment_name",
        "project_id",
        "project_name",
    ]
    grouped = []
    fuel = records["الوقود"]
    if not fuel.empty:
        sort_columns = ["date", "id"] if "id" in fuel else ["date"]
        fuel = fuel.sort_values(sort_columns)
        fuel_summary = fuel.groupby(keys, as_index=False).agg(
            fuel_liters=("liters", "sum"),
            first_meter_reading=("meter_reading", "first"),
            last_meter_reading=("meter_reading", "last"),
        )
        fuel_summary["meter_distance"] = (
            fuel_summary["last_meter_reading"]
            - fuel_summary["first_meter_reading"]
        )
        valid_readings = (
            (fuel_summary["fuel_liters"] > 0)
            & (fuel_summary["meter_distance"] >= 0)
        )
        fuel_summary["fuel_efficiency"] = (
            fuel_summary["meter_distance"] / fuel_summary["fuel_liters"]
        ).where(valid_readings)
        grouped.append(fuel_summary)

    for category, source_column, output_column in (
        ("الزيوت", "total", "oil_cost"),
        ("قطع الغيار", "parts_cost", "parts_cost"),
    ):
        frame = records[category]
        if frame.empty:
            continue
        category_summary = (
            frame.groupby(keys, as_index=False)[source_column]
            .sum()
            .rename(columns={source_column: output_column})
        )
        if category == "قطع الغيار":
            category_summary = category_summary.merge(
                frame.groupby(keys, as_index=False)["external_repair"].sum(),
                on=keys,
                how="left",
            )
        grouped.append(category_summary)

    operating = records["كارت التشغيل"]
    if not operating.empty:
        operating_summary = operating.groupby(keys, as_index=False).agg(
            operating_total_hours=("total_hours", "sum"),
            working_hours=("working_hours", "sum"),
            repair_hours=("repair_hours", "sum"),
            standby_hours=("standby_hours", "sum"),
            overtime_hours=("overtime_hours", "sum"),
        )
        rates = operating_summary.apply(
            lambda row: operating_rates(
                row["operating_total_hours"],
                row["working_hours"],
                row["repair_hours"],
            ),
            axis=1,
        )
        operating_summary["availability"] = rates.map(lambda result: result[0])
        operating_summary["utilization"] = rates.map(lambda result: result[1])
        grouped.append(operating_summary)
    if not grouped:
        return pd.DataFrame(
            columns=keys
            + [
                "fuel_liters",
                "first_meter_reading",
                "last_meter_reading",
                "meter_distance",
                "fuel_efficiency",
                "oil_cost",
                "parts_cost",
                "external_repair",
                "operating_total_hours",
                "working_hours",
                "repair_hours",
                "standby_hours",
                "overtime_hours",
                "availability",
                "utilization",
                "known_cost",
            ]
        )
    summary = grouped[0]
    for frame in grouped[1:]:
        summary = summary.merge(frame, on=keys, how="outer")
    optional_columns = [
        "first_meter_reading",
        "last_meter_reading",
        "meter_distance",
        "fuel_efficiency",
        "availability",
        "utilization",
    ]
    for column in optional_columns:
        if column not in summary:
            summary[column] = pd.NA
    metric_columns = [
        "fuel_liters",
        "oil_cost",
        "parts_cost",
        "external_repair",
        "operating_total_hours",
        "working_hours",
        "repair_hours",
        "standby_hours",
        "overtime_hours",
    ]
    for column in metric_columns:
        if column not in summary:
            summary[column] = 0
    summary[metric_columns] = summary[metric_columns].fillna(0)
    summary["known_cost"] = (
        summary["oil_cost"] + summary["parts_cost"] + summary["external_repair"]
    )
    return summary.sort_values(["project_name", "equipment_code"])


def operating_rates(total_hours, working_hours, repair_hours):
    if total_hours <= 0 or repair_hours < 0 or repair_hours > total_hours:
        return None, None
    available_hours = total_hours - repair_hours
    availability = available_hours / total_hours * 100
    utilization = working_hours / total_hours * 100
    return availability, utilization
