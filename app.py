import os
from datetime import date
from io import BytesIO

import pandas as pd
import streamlit as st

from database_config import configure_database_environment


st.set_page_config(page_title="نظام تكاليف المعدات", page_icon=":material/construction:", layout="wide")
configure_database_environment(lambda: st.secrets)

from auth import hash_password, verify_password
from db import IS_POSTGRES, IntegrityError, connect, init_db, read_sql_query
from fleet_import import SOURCE_FILE, import_fleet_if_changed
from reports import monthly_records, monthly_summary, operating_rates
from company_print import build_company_form


init_db()
startup_import = import_fleet_if_changed()
if startup_import:
    st.session_state["fleet_import_notice"] = startup_import

allow_initial_admin_setup = os.environ.get(
    "SIAC_ALLOW_INITIAL_ADMIN_SETUP", "true"
).strip().lower() in {"1", "true", "yes", "on"}


def rows(table):
    con = connect()
    data = read_sql_query(f"SELECT * FROM {table}", con)
    con.close()
    return data


def current_project_scope():
    user = st.session_state.get("auth_user")
    if user and user.get("role") != "admin":
        return True, user.get("project_id")
    return False, None


def empty_equipment_options():
    return pd.DataFrame(
        columns=[
            "id", "equipment_code", "name", "equipment_type", "model",
            "license_no", "plant_type", "project_id", "status", "source",
        ]
    )


def equipment_options(project_id=None, include_legacy=False):
    scoped, assigned_project_id = current_project_scope()
    if scoped:
        if assigned_project_id is None:
            return empty_equipment_options()
        if project_id is not None and int(project_id) != int(assigned_project_id):
            return empty_equipment_options()
        project_id = int(assigned_project_id)

    con = connect()
    legacy_filter = "" if include_legacy else " AND COALESCE(source,'')!='legacy'"
    if project_id is not None:
        df = read_sql_query(
            "SELECT id,equipment_code,name,equipment_type,model,license_no,plant_type,"
            "project_id,status,source FROM equipment "
            "WHERE project_id=?" + legacy_filter + " ORDER BY equipment_code",
            con,
            params=(project_id,),
        )
    else:
        df = read_sql_query(
            "SELECT id,equipment_code,name,equipment_type,model,license_no,plant_type,"
            "project_id,status,source FROM equipment "
            "WHERE 1=1" + legacy_filter + " ORDER BY equipment_code",
            con,
        )
    con.close()
    return df


def project_options(include_legacy=False):
    scoped, assigned_project_id = current_project_scope()
    if scoped and assigned_project_id is None:
        return pd.DataFrame(columns=["id", "name", "code", "source"])

    con = connect()
    legacy_filter = "" if include_legacy else " AND COALESCE(source,'')!='legacy'"
    project_filter = " AND id=?" if scoped else ""
    params = (int(assigned_project_id),) if scoped else ()
    df = read_sql_query(
        "SELECT id,name,code,source FROM projects WHERE active=1"
        + legacy_filter + project_filter + " ORDER BY name",
        con,
        params=params,
    )
    con.close()
    return df


def equipment_label(equipment_id, equipment):
    row = equipment.loc[equipment["id"] == equipment_id].iloc[0]
    return f"{row['equipment_code']} - {row['name']}"


def excel_download(df, filename, sheet_name="تقرير"):
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
        df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
        workbook = writer.book
        worksheet = writer.sheets[sheet_name[:31]]
        worksheet.right_to_left()
        worksheet.set_row(0, 24)
    st.download_button(
        "تنزيل Excel",
        data=buffer.getvalue(),
        file_name=filename,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


st.markdown(
    """
    <style>
    .stApp {direction: rtl;}
    [data-testid="stSidebar"] {direction: rtl;}
    @media print {
      [data-testid="stSidebar"], [data-testid="stHeader"], .stButton, .stDownloadButton {display:none!important;}
      .stApp {direction: rtl;}
    }
    </style>
    """,
    unsafe_allow_html=True,
)

authenticated = st.session_state.get("auth_user")
if authenticated:
    con = connect()
    account = con.execute(
        "SELECT username,display_name,role,active,project_id FROM users WHERE username=?",
        (authenticated["username"],),
    ).fetchone()
    con.close()
    if account is None or not account["active"]:
        st.session_state.pop("auth_user", None)
        st.error("الحساب غير نشط أو لم يعد موجودًا. سجّل الدخول بحساب صالح.")
        authenticated = None
    else:
        authenticated = dict(account)
        st.session_state.auth_user = authenticated

if not authenticated:
    con = connect()
    has_admin_password = con.execute(
        """
        SELECT COUNT(*) FROM users
        WHERE role='admin' AND active=1
              AND password_hash IS NOT NULL AND password_hash!=''
        """
    ).fetchone()[0] > 0
    con.close()

    if not has_admin_password and not allow_initial_admin_setup:
        st.title("تهيئة النظام غير مكتملة")
        st.error(
            "إعداد المدير الأولي معطل في بيئة الاستضافة. "
            "يجب نقل قاعدة بيانات مهيأة قبل إتاحة النظام للمستخدمين."
        )
        st.stop()

    if not has_admin_password:
        st.title("إعداد مدير النظام")
        st.info("أنشئ كلمة مرور المدير للبدء. لا توجد كلمة مرور افتراضية.")
        with st.form("initial_admin_setup"):
            admin_name = st.text_input(
                "اسم المدير", value="مدير النظام", key="initial_admin_name"
            )
            password = st.text_input(
                "كلمة مرور جديدة",
                type="password",
                key="initial_admin_password",
            )
            password_confirm = st.text_input(
                "تأكيد كلمة المرور",
                type="password",
                key="initial_admin_password_confirm",
            )
            setup_submitted = st.form_submit_button("إنشاء حساب المدير")
        if setup_submitted:
            if len(password) < 12:
                st.error("يجب أن تتكون كلمة المرور من 12 حرفًا على الأقل.")
            elif password != password_confirm:
                st.error("كلمتا المرور غير متطابقتين.")
            else:
                con = connect()
                con.execute(
                    """
                    UPDATE users
                    SET display_name=?,password_hash=?,active=1
                    WHERE username='admin' AND role='admin'
                    """,
                    (admin_name.strip() or "مدير النظام", hash_password(password)),
                )
                con.commit()
                con.close()
                st.success("تم إعداد حساب المدير. سجّل الدخول للمتابعة.")
                st.rerun()
    else:
        st.title("تسجيل الدخول")
        with st.form("login_form"):
            username = st.text_input("اسم المستخدم", key="login_username")
            password = st.text_input(
                "كلمة المرور", type="password", key="login_password"
            )
            login_submitted = st.form_submit_button("دخول")
        if login_submitted:
            con = connect()
            account = con.execute(
                """
                SELECT username,display_name,role,password_hash,active,project_id
                FROM users WHERE username=?
                """,
                (username.strip(),),
            ).fetchone()
            con.close()
            if (
                account is not None
                and account["active"]
                and account["password_hash"]
                and verify_password(password, account["password_hash"])
            ):
                st.session_state.auth_user = {
                    "username": account["username"],
                    "display_name": account["display_name"],
                    "role": account["role"],
                    "project_id": account["project_id"],
                }
                st.rerun()
            st.error("اسم المستخدم أو كلمة المرور غير صحيحة، أو أن الحساب غير نشط.")
    st.stop()

st.session_state.user = authenticated["username"]
is_admin = authenticated["role"] == "admin"
can_enter = authenticated["role"] in {"admin", "operator"}
can_review = authenticated["role"] in {"admin", "reviewer"}
project_role_names = {
    "admin": "مدير النظام",
    "operator": "مشغل مشروع",
    "reviewer": "مراجع مشروع",
}
scoped_projects = project_options() if not is_admin else pd.DataFrame()
if not is_admin and (
    authenticated["project_id"] is None or scoped_projects.empty
):
    with st.sidebar:
        st.write(f"المستخدم: **{authenticated['display_name']}**")
        st.caption(f"الصلاحية: {project_role_names[authenticated['role']]}")
        if st.button("تسجيل الخروج", key="logout_unassigned"):
            st.session_state.pop("auth_user", None)
            st.rerun()
    st.error("حسابك غير مربوط بمشروع نشط. اطلب من مدير النظام تعيين المشروع.")
    st.stop()

with st.sidebar:
    st.write(f"المستخدم: **{authenticated['display_name']}**")
    st.caption(f"الصلاحية: {project_role_names[authenticated['role']]}")
    if not is_admin:
        st.caption(f"المشروع: {scoped_projects.iloc[0]['name']}")
    if st.button("تسجيل الخروج", key="logout"):
        st.session_state.pop("auth_user", None)
        st.rerun()

st.title("نظام إدارة تكاليف ومستهلكات المعدات والمركبات")
if IS_POSTGRES:
    st.caption("قاعدة البيانات المتصلة: PostgreSQL")
else:
    st.warning(
        "التطبيق يعمل حاليًا على SQLite وليس Supabase. عند النشر على "
        "Streamlit Community Cloud أضف DATABASE_URL و"
        "SIAC_REQUIRE_DATABASE_URL=true إلى Secrets ثم أعد تشغيل التطبيق."
    )

tab_dashboard, tab_entry, tab_admin, tab_review, tab_reports, tab_print = st.tabs(
    ["لوحة المتابعة", "تسجيل الحركة", "المشروعات والمعدات", "المراجعة والاعتماد", "التقارير", "نماذج الطباعة"]
)

with tab_dashboard:
    con = connect()
    scope_id = None if is_admin else int(authenticated["project_id"])
    if is_admin:
        kpis = [
            ("المعدات", con.execute("SELECT COUNT(*) FROM equipment WHERE COALESCE(source,'')!='legacy'").fetchone()[0]),
            ("المشروعات", con.execute("SELECT COUNT(*) FROM projects WHERE COALESCE(source,'')!='legacy'").fetchone()[0]),
            ("حركات الوقود", con.execute("SELECT COUNT(*) FROM fuel").fetchone()[0]),
            ("حركات قطع الغيار", con.execute("SELECT COUNT(*) FROM parts").fetchone()[0]),
        ]
    else:
        kpis = [
            ("المعدات", con.execute("SELECT COUNT(*) FROM equipment WHERE COALESCE(source,'')!='legacy' AND project_id=?", (scope_id,)).fetchone()[0]),
            ("المشروعات", con.execute("SELECT COUNT(*) FROM projects WHERE COALESCE(source,'')!='legacy' AND active=1 AND id=?", (scope_id,)).fetchone()[0]),
            ("حركات الوقود", con.execute("SELECT COUNT(*) FROM fuel WHERE project_id=?", (scope_id,)).fetchone()[0]),
            ("حركات قطع الغيار", con.execute("SELECT COUNT(*) FROM parts WHERE project_id=?", (scope_id,)).fetchone()[0]),
        ]
    if is_admin and IS_POSTGRES and not any(value for _, value in kpis[:2]):
        raw_counts = con.execute(
            "SELECT (SELECT COUNT(*) FROM equipment), "
            "(SELECT COUNT(*) FROM projects)"
        ).fetchone()
        if raw_counts[0] or raw_counts[1]:
            st.warning(
                "توجد سجلات معدات أو مشروعات في PostgreSQL لكنها غير ظاهرة "
                "في لوحة المتابعة لأنها مصنفة كسجلات قديمة. راجع مصدر السجلات "
                "من صفحة إدارة المعدات والمشروعات."
            )
        else:
            st.error(
                "اتصال PostgreSQL نشط، لكن جدولي المعدات والمشروعات فارغان. "
                "تحقق أن DATABASE_URL في أسرار Streamlit يشير إلى قاعدة "
                "Supabase التي نُقلت إليها البيانات."
            )
    con.close()
    cols = st.columns(4)
    for col, (label, value) in zip(cols, kpis):
        col.metric(label, f"{value:,}")

    projects = project_options()
    if not projects.empty:
        chosen = st.selectbox("المشروع", projects["name"].tolist())
        pid = int(projects.loc[projects["name"] == chosen, "id"].iloc[0])
        st.subheader("معدات المشروع")
        st.dataframe(
            equipment_options(pid).drop(columns=["project_id"]),
            hide_index=True,
        )

with tab_entry:
    if not can_enter:
        st.info("حسابك للقراءة والمراجعة فقط؛ إدخال الحركات مخصص للمشغل ومدير النظام.")
    projects = project_options()
    if projects.empty:
        st.warning("لا توجد مشروعات مسجلة.")
    else:
        project_name = st.selectbox("اسم المشروع", projects["name"].tolist(), key="entry_project")
        project_id = int(projects.loc[projects["name"] == project_name, "id"].iloc[0])
        equipment = equipment_options(project_id)
        if equipment.empty:
            st.info("لا توجد معدات مرتبطة بهذا المشروع.")
        else:
            equipment_id = st.selectbox(
                "المعدة",
                equipment["id"].tolist(),
                format_func=lambda value: equipment_label(value, equipment),
                key="entry_equipment",
            )
            movement_type = st.radio(
                "نوع الحركة",
                ["الوقود", "الزيوت والشحوم", "قطع الغيار والإصلاحات", "كارت التشغيل"],
                index=0,
                horizontal=True,
            )

            if movement_type == "الوقود":
                with st.form("fuel_form"):
                    c1, c2, c3 = st.columns(3)
                    move_date = c1.date_input("تاريخ الصرف", value=date.today())
                    liters = c2.number_input("الكمية باللتر", min_value=0.0, step=1.0)
                    meter = c3.number_input("قراءة العداد", min_value=0.0, step=1.0)
                    c1, c2, c3 = st.columns(3)
                    source = c1.selectbox("جهة الصرف", ["المخزن", "كارت توتال", "محطة خارجية", "أخرى"])
                    issue_no = c2.text_input("رقم أمر الصرف")
                    supplied_by = c3.text_input("اسم القائم بالتموين")
                    if st.form_submit_button("حفظ الحركة", disabled=not can_enter):
                        con = connect()
                        con.execute(
                            "INSERT INTO fuel(equipment_id,project_id,date,liters,meter_reading,source,issue_no,supplied_by,created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?)",
                            (equipment_id, project_id, str(move_date), liters, meter, source, issue_no, supplied_by, str(date.today())),
                        )
                        con.commit()
                        con.close()
                        st.success("تم حفظ حركة الوقود.")

            elif movement_type == "الزيوت والشحوم":
                c1, c2, c3 = st.columns(3)
                move_date = c1.date_input("التاريخ", value=date.today())
                item_type = c2.text_input("نوع الزيت / الشحم")
                purpose = c3.radio("الهدف", ["تزويد", "صيانة"], horizontal=True)
                c1, c2, c3 = st.columns(3)
                maintenance_type = c1.selectbox("بند الصيانة", ["A1","B1","A2","C","A3","B2","A4","D","مخصص"])
                source = c2.selectbox("جهة الصرف", ["المخزن","كارت توتال","محطة خارجية","أخرى"])
                issue_no = c3.text_input("رقم أمر الصرف")
                c1, c2, c3 = st.columns(3)
                quantity = c1.number_input("الكمية", min_value=0.0, step=0.1)
                unit_price = c2.number_input("سعر الوحدة", min_value=0.0, step=1.0)
                total = quantity * unit_price
                c3.metric("الإجمالي", f"{total:,.2f}")
                if st.button(
                    "حفظ الحركة",
                    key="save_oil_movement",
                    disabled=not can_enter,
                ):
                    con = connect()
                    con.execute(
                        "INSERT INTO oils(equipment_id,project_id,date,item_type,purpose,maintenance_type,source,issue_no,quantity,unit_price,total,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (equipment_id, project_id, str(move_date), item_type, purpose, maintenance_type, source, issue_no, quantity, unit_price, total, str(date.today())),
                    )
                    con.commit()
                    con.close()
                    st.success("تم حفظ حركة الزيوت والشحوم.")

            elif movement_type == "قطع الغيار والإصلاحات":
                c1, c2, c3 = st.columns(3)
                move_date = c1.date_input("التاريخ", value=date.today())
                description = c2.text_input("بيان قطعة الغيار / الإصلاح")
                source = c3.selectbox("جهة الصرف", ["المخزن","كارت توتال","مورد","ورشة خارجية","أخرى"])
                c1, c2, c3 = st.columns(3)
                issue_no = c1.text_input("رقم أمر الصرف")
                quantity = c2.number_input("العدد", min_value=0.0, step=1.0)
                unit_price = c3.number_input("سعر الوحدة", min_value=0.0, step=1.0)
                external_repair = st.number_input("الإصلاحات الخارجية", min_value=0.0, step=1.0)
                parts_cost = quantity * unit_price
                total_cost = parts_cost + external_repair
                metric_col1, metric_col2 = st.columns(2)
                metric_col1.metric("تكلفة قطع الغيار", f"{parts_cost:,.2f}")
                metric_col2.metric("الإجمالي شامل الإصلاحات", f"{total_cost:,.2f}")
                if st.button(
                    "حفظ الحركة",
                    key="save_parts_movement",
                    disabled=not can_enter,
                ):
                    con = connect()
                    con.execute(
                        "INSERT INTO parts(equipment_id,project_id,date,description,source,issue_no,quantity,unit_price,parts_cost,external_repair,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (equipment_id, project_id, str(move_date), description, source, issue_no, quantity, unit_price, parts_cost, external_repair, str(date.today())),
                    )
                    con.commit()
                    con.close()
                    st.success("تم حفظ حركة قطع الغيار والإصلاحات.")

            else:
                with st.form("operating_form"):
                    c1, c2, c3 = st.columns(3)
                    move_date = c1.date_input("التاريخ", value=date.today())
                    total_hours = c2.number_input("إجمالي الساعات", min_value=0.0, step=1.0)
                    working_hours = c3.number_input("ساعات العمل", min_value=0.0, step=1.0)
                    c1, c2, c3 = st.columns(3)
                    repair_hours = c1.number_input("تحت الإصلاح", min_value=0.0, step=1.0)
                    standby_hours = c2.number_input("ساعات التوقف", min_value=0.0, step=1.0)
                    overtime_hours = c3.number_input("ساعات العمل الإضافية", min_value=0.0, step=1.0)
                    location = st.text_input("مكان العمل")
                    maintenance_items = st.text_area("بنود الصيانة")
                    availability, utilization = operating_rates(
                        total_hours, working_hours, repair_hours
                    )
                    c1, c2 = st.columns(2)
                    c1.metric(
                        "التوافر %",
                        f"{availability:.2f}" if availability is not None else "—",
                    )
                    c2.metric(
                        "الاستخدام %",
                        f"{utilization:.2f}" if utilization is not None else "—",
                    )
                    if st.form_submit_button("حفظ الحركة", disabled=not can_enter):
                        con = connect()
                        con.execute(
                            "INSERT INTO operating_cards(equipment_id,project_id,date,total_hours,working_hours,repair_hours,standby_hours,overtime_hours,location,maintenance_items,created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (equipment_id, project_id, str(move_date), total_hours, working_hours, repair_hours, standby_hours, overtime_hours, location, maintenance_items, str(date.today())),
                        )
                        con.commit()
                        con.close()
                        st.success("تم حفظ كارت التشغيل.")

def render_admin_page():
    sub1, sub2, sub3, sub4, sub5 = st.tabs(
        ["استيراد قاعدة الأسطول", "المشروعات", "المعدات", "نقل المعدات", "المستخدمون"]
    )
    with sub1:
        if st.session_state.get("fleet_import_notice"):
            result = st.session_state.pop("fleet_import_notice")
            st.success(
                f"تم استيراد الأسطول: {result['inserted']} معدة جديدة، "
                f"تحديث {result['updated']} معدة، وإضافة {result['projects']} مشروع."
            )
        if SOURCE_FILE.exists():
            con = connect()
            equipment_count = con.execute(
                "SELECT COUNT(*) FROM equipment WHERE source='fleet_master'"
            ).fetchone()[0]
            project_count = con.execute(
                "SELECT COUNT(*) FROM projects WHERE source='fleet_master'"
            ).fetchone()[0]
            con.close()
            st.write(
                f"المصدر: `{SOURCE_FILE.name}` — المعدات الموثقة: "
                f"{equipment_count:,} — المشروعات المستوردة: {project_count:,}"
            )
            st.caption(
                "لتحديث المصدر بعد تعديل ملف XLSM، شغّل extract_fleet.py أولاً، "
                "ثم استخدم زر المزامنة. سجلات المصروفات لا تُحذف."
            )
            if st.button("مزامنة قاعدة الأسطول الآن", disabled=not is_admin):
                result = import_fleet_if_changed(force=True)
                st.session_state["fleet_import_notice"] = result
                st.rerun()
        else:
            con = connect()
            equipment_count = con.execute(
                "SELECT COUNT(*) FROM equipment"
            ).fetchone()[0]
            project_count = con.execute(
                "SELECT COUNT(*) FROM projects"
            ).fetchone()[0]
            con.close()
            if equipment_count or project_count:
                st.info(
                    f"ملف fleet_data.json غير مرفق، لكن قاعدة البيانات تحتوي "
                    f"{equipment_count:,} معدة و{project_count:,} مشروع. "
                    "الملف مطلوب لمزامنة مصدر XLSM فقط، وليس لعرض البيانات."
                )
            elif IS_POSTGRES:
                st.warning(
                    "اتصال PostgreSQL نشط، لكن جداول المعدات والمشروعات فارغة. "
                    "تحقق من نقل البيانات إلى قاعدة Supabase هذه."
                )
            else:
                st.warning(
                    "لا يوجد fleet_data.json وقاعدة SQLite الحالية فارغة. "
                    "على Streamlit Community Cloud تأكد من ضبط DATABASE_URL "
                    "في Secrets."
                )

        con = connect()
        legacy_count = con.execute(
            "SELECT COUNT(*) FROM equipment WHERE source='legacy'"
        ).fetchone()[0]
        con.close()
        if legacy_count:
            st.info(
                f"يوجد {legacy_count} سجل قديم غير مطابق تم الاحتفاظ به "
                "للمراجعة ولم يعد يظهر في قوائم التسجيل."
            )

    with sub2:
        projects = project_options(include_legacy=True)
        with st.form("project_form"):
            name = st.text_input("اسم المشروع")
            code = st.text_input("كود المشروع")
            if st.form_submit_button("إضافة مشروع", disabled=not is_admin):
                if not name.strip():
                    st.error("اسم المشروع مطلوب.")
                else:
                    con = connect()
                    try:
                        con.execute(
                            "INSERT INTO projects(name,code,source) VALUES(?,?, 'manual')",
                            (name.strip(), code.strip() or None),
                        )
                        con.commit()
                        st.success("تمت إضافة المشروع.")
                    except IntegrityError:
                        st.error("يوجد مشروع مسجل بهذا الاسم بالفعل.")
                    finally:
                        con.close()
        if not projects.empty:
            project_id = st.selectbox(
                "اختيار مشروع للتعديل",
                projects["id"].tolist(),
                format_func=lambda value: projects.loc[
                    projects["id"] == value, "name"
                ].iloc[0],
                key="edit_project_id",
            )
            project = projects.loc[projects["id"] == project_id].iloc[0]
            with st.form(f"edit_project_{project_id}"):
                edited_name = st.text_input("اسم المشروع", value=project["name"])
                edited_code = st.text_input(
                    "كود المشروع", value=project["code"] or ""
                )
                if st.form_submit_button("حفظ تعديلات المشروع", disabled=not is_admin):
                    if not edited_name.strip():
                        st.error("اسم المشروع مطلوب.")
                    else:
                        con = connect()
                        try:
                            con.execute(
                                "UPDATE projects SET name=?,code=?,source='manual' WHERE id=?",
                                (edited_name.strip(), edited_code.strip() or None, project_id),
                            )
                            con.commit()
                            st.success("تم تحديث المشروع.")
                        except IntegrityError:
                            st.error("يوجد مشروع آخر مسجل بهذا الاسم.")
                        finally:
                            con.close()
        st.dataframe(project_options(include_legacy=True), hide_index=True)

    with sub3:
        with st.form("equipment_form"):
            c1, c2, c3 = st.columns(3)
            code = c1.text_input("كود المعدة")
            name = c2.text_input("اسم المعدة")
            equipment_type = c3.text_input("النوع")
            c1, c2, c3 = st.columns(3)
            model = c1.text_input("الموديل")
            license_no = c2.text_input("رقم اللوحة")
            plant_type = c3.text_input("الفئة")
            projects = project_options()
            if projects.empty:
                st.warning("أضف مشروعًا قبل تسجيل المعدات.")
                project_name = None
            else:
                project_name = st.selectbox("المشروع الحالي", projects["name"].tolist())
            status = st.text_input("الحالة", value="Working")
            if st.form_submit_button("إضافة معدة", disabled=not is_admin):
                if not code.strip() or not name.strip() or project_name is None:
                    st.error("كود المعدة واسمها ومشروعها حقول مطلوبة.")
                else:
                    con = connect()
                    project = con.execute(
                        "SELECT id FROM projects WHERE name=?", (project_name,)
                    ).fetchone()
                    try:
                        con.execute(
                            """
                            INSERT INTO equipment(
                                equipment_code,name,equipment_type,model,license_no,
                                plant_type,project_id,status,source
                            ) VALUES(?,?,?,?,?,?,?,?, 'manual')
                            """,
                            (
                                code.strip(), name.strip(), equipment_type, model,
                                license_no, plant_type, project["id"], status,
                            ),
                        )
                        con.commit()
                        st.success("تمت إضافة المعدة.")
                    except IntegrityError:
                        st.error("كود المعدة مستخدم بالفعل.")
                    finally:
                        con.close()

        all_equipment = equipment_options(include_legacy=True)
        if not all_equipment.empty:
            equipment_id = st.selectbox(
                "اختيار معدة للتعديل",
                all_equipment["id"].tolist(),
                format_func=lambda value: equipment_label(value, all_equipment),
                key="edit_equipment_id",
            )
            equipment_record = all_equipment.loc[
                all_equipment["id"] == equipment_id
            ].iloc[0]
            all_projects = project_options(include_legacy=True)
            project_ids = [None] + all_projects["id"].tolist()
            project_names = {
                int(row["id"]): row["name"] for _, row in all_projects.iterrows()
            }
            if equipment_record["source"] == "legacy":
                st.warning(
                    "هذا سجل قديم مستورد بصورة غير صحيحة سابقًا. "
                    "حفظ التعديل يحوله إلى سجل يدوي ظاهر في قوائم النظام."
                )
            with st.form(f"edit_equipment_{equipment_id}"):
                c1, c2, c3 = st.columns(3)
                edited_code = c1.text_input(
                    "كود المعدة", value=equipment_record["equipment_code"],
                    key=f"edit_code_{equipment_id}",
                )
                edited_name = c2.text_input(
                    "اسم المعدة", value=equipment_record["name"],
                    key=f"edit_name_{equipment_id}",
                )
                edited_type = c3.text_input(
                    "النوع", value=equipment_record["equipment_type"] or "",
                    key=f"edit_type_{equipment_id}",
                )
                c1, c2, c3 = st.columns(3)
                edited_model = c1.text_input(
                    "الموديل", value=equipment_record["model"] or "",
                    key=f"edit_model_{equipment_id}",
                )
                edited_license = c2.text_input(
                    "رقم اللوحة", value=equipment_record["license_no"] or "",
                    key=f"edit_license_{equipment_id}",
                )
                edited_plant_type = c3.text_input(
                    "الفئة", value=equipment_record["plant_type"] or "",
                    key=f"edit_plant_{equipment_id}",
                )
                current_project = (
                    int(equipment_record["project_id"])
                    if pd.notna(equipment_record["project_id"])
                    else None
                )
                if current_project not in project_ids:
                    project_ids.append(current_project)
                    project_names[current_project] = "مشروع غير نشط"
                edited_project = st.selectbox(
                    "المشروع الحالي",
                    project_ids,
                    index=project_ids.index(current_project),
                    format_func=lambda value: (
                        "بدون مشروع" if value is None else project_names[value]
                    ),
                    key=f"edit_project_for_equipment_{equipment_id}",
                )
                edited_status = st.text_input(
                    "الحالة", value=equipment_record["status"] or "",
                    key=f"edit_status_{equipment_id}",
                )
                if st.form_submit_button("حفظ تعديلات المعدة", disabled=not is_admin):
                    if not edited_code.strip() or not edited_name.strip():
                        st.error("كود المعدة واسمها حقول مطلوبة.")
                    else:
                        con = connect()
                        try:
                            old_project = con.execute(
                                "SELECT project_id FROM equipment WHERE id=?",
                                (equipment_id,),
                            ).fetchone()["project_id"]
                            con.execute(
                                """
                                UPDATE equipment SET equipment_code=?,name=?,equipment_type=?,
                                    model=?,license_no=?,plant_type=?,project_id=?,status=?,
                                    source=CASE WHEN source='legacy' THEN 'manual' ELSE source END
                                WHERE id=?
                                """,
                                (
                                    edited_code.strip(), edited_name.strip(), edited_type,
                                    edited_model, edited_license, edited_plant_type,
                                    edited_project, edited_status, equipment_id,
                                ),
                            )
                            if old_project != edited_project:
                                con.execute(
                                    """
                                    INSERT INTO equipment_movements(
                                        equipment_id,from_project_id,to_project_id,moved_at,note,created_by
                                    ) VALUES(?,?,?,?,?,?)
                                    """,
                                    (
                                        equipment_id, old_project, edited_project,
                                        date.today().isoformat(),
                                        "تعديل موقع المعدة من لوحة الإدارة",
                                        st.session_state.user,
                                    ),
                                )
                            con.commit()
                            st.success("تم تحديث المعدة وتسجيل حركة المشروع إن تغيّر.")
                        except IntegrityError:
                            con.rollback()
                            st.error("كود المعدة مستخدم بالفعل.")
                        finally:
                            con.close()
            st.dataframe(
                all_equipment.merge(
                    all_projects[["id", "name"]],
                    left_on="project_id",
                    right_on="id",
                    how="left",
                    suffixes=("", "_project"),
                ).drop(columns=["id_project"], errors="ignore"),
                hide_index=True,
            )

    with sub4:
        projects = project_options()
        equipment = equipment_options()
        if equipment.empty:
            st.info("لا توجد معدات.")
        else:
            eq_id = st.selectbox(
                "المعدة للنقل",
                equipment["id"].tolist(),
                format_func=lambda value: equipment_label(value, equipment),
                key="move_eq",
            )
            to_name = st.selectbox("نقل إلى", projects["name"].tolist(), key="move_to")
            note = st.text_input("ملاحظة النقل")
            if st.button("تسجيل النقل", disabled=not is_admin):
                con = connect()
                current = con.execute("SELECT project_id FROM equipment WHERE id=?", (eq_id,)).fetchone()[0]
                to_id = con.execute("SELECT id FROM projects WHERE name=?", (to_name,)).fetchone()[0]
                con.execute("UPDATE equipment SET project_id=? WHERE id=?", (to_id, eq_id))
                con.execute(
                    "INSERT INTO equipment_movements(equipment_id,from_project_id,to_project_id,moved_at,note,created_by) VALUES(?,?,?,?,?,?)",
                    (eq_id, current, to_id, str(date.today()), note, st.session_state.user),
                )
                con.commit()
                con.close()
                st.success("تم نقل المعدة وتسجيل الحركة.")

    with sub5:
        if not is_admin:
            st.info("إنشاء الحسابات وتعديلها يتطلب صلاحية مدير النظام.")
        role_titles = {
            "admin": "مدير النظام",
            "operator": "مشغل",
            "reviewer": "مراجع",
        }
        assignable_projects = project_options()
        project_names = {
            int(row["id"]): row["name"]
            for _, row in assignable_projects.iterrows()
        }
        project_ids = [None] + list(project_names)

        def project_label(value):
            return "— بدون مشروع —" if value is None else project_names[int(value)]

        with st.form("create_user_form"):
            new_username = st.text_input(
                "اسم المستخدم الجديد", key="new_username"
            )
            new_display_name = st.text_input(
                "الاسم الظاهر", key="new_display_name"
            )
            new_role = st.selectbox(
                "الصلاحية",
                list(role_titles),
                format_func=lambda role: role_titles[role],
                key="new_user_role",
            )
            new_project_id = st.selectbox(
                "المشروع المخصص",
                project_ids,
                format_func=project_label,
                key="new_user_project",
            )
            new_password = st.text_input(
                "كلمة المرور الأولية",
                type="password",
                key="new_user_password",
            )
            if st.form_submit_button("إنشاء مستخدم", disabled=not is_admin):
                if not new_username.strip() or not new_display_name.strip():
                    st.error("اسم المستخدم والاسم الظاهر مطلوبان.")
                elif len(new_password) < 12:
                    st.error("يجب أن تتكون كلمة المرور من 12 حرفًا على الأقل.")
                elif new_role != "admin" and new_project_id is None:
                    st.error("اختر المشروع الذي سيُسمح لهذا الحساب بالوصول إليه.")
                else:
                    con = connect()
                    try:
                        con.execute(
                            """
                            INSERT INTO users(
                                username,display_name,role,password_hash,
                                project_id,active
                            ) VALUES(?,?,?,?,?,1)
                            """,
                            (
                                new_username.strip(),
                                new_display_name.strip(),
                                new_role,
                                hash_password(new_password),
                                (
                                    int(new_project_id)
                                    if new_role != "admin" and new_project_id is not None
                                    else None
                                ),
                            ),
                        )
                        con.commit()
                        st.success(
                            "تم إنشاء المستخدم وربطه بالمشروع."
                            if new_role != "admin"
                            else "تم إنشاء حساب مدير النظام."
                        )
                    except IntegrityError:
                        st.error("اسم المستخدم مستخدم بالفعل.")
                    finally:
                        con.close()

        con = connect()
        users = read_sql_query(
            """
            SELECT u.id,u.username,u.display_name,u.role,u.active,
                   u.project_id,p.name project_name
            FROM users u LEFT JOIN projects p ON p.id=u.project_id
            ORDER BY u.username
            """,
            con,
        )
        con.close()
        if not users.empty:
            selected_user_id = st.selectbox(
                "اختيار مستخدم للتعديل",
                users["id"].tolist(),
                format_func=lambda user_id: users.loc[
                    users["id"] == user_id, "username"
                ].iloc[0],
                key="manage_user_id",
            )
            selected_user = users.loc[
                users["id"] == selected_user_id
            ].iloc[0]
            editable_projects = project_options(include_legacy=True)
            editable_project_names = {
                int(row["id"]): row["name"]
                for _, row in editable_projects.iterrows()
            }
            current_project_id = (
                int(selected_user["project_id"])
                if pd.notna(selected_user["project_id"])
                else None
            )
            editable_project_ids = [None] + list(editable_project_names)
            if (
                current_project_id is not None
                and current_project_id not in editable_project_names
            ):
                editable_project_ids.append(current_project_id)
                editable_project_names[current_project_id] = (
                    selected_user["project_name"] or "مشروع غير نشط"
                )

            def editable_project_label(value):
                return (
                    "— بدون مشروع —"
                    if value is None
                    else editable_project_names[int(value)]
                )

            with st.form(f"edit_user_{selected_user_id}"):
                edited_display_name = st.text_input(
                    "الاسم الظاهر",
                    value=selected_user["display_name"],
                    key=f"user_name_{selected_user_id}",
                )
                edited_role = st.selectbox(
                    "الصلاحية",
                    list(role_titles),
                    index=list(role_titles).index(selected_user["role"]),
                    format_func=lambda role: role_titles[role],
                    key=f"user_role_{selected_user_id}",
                )
                edited_project_id = st.selectbox(
                    "المشروع المخصص",
                    editable_project_ids,
                    index=editable_project_ids.index(current_project_id),
                    format_func=editable_project_label,
                    key=f"user_project_{selected_user_id}",
                )
                edited_active = st.checkbox(
                    "الحساب نشط",
                    value=bool(selected_user["active"]),
                    key=f"user_active_{selected_user_id}",
                )
                reset_password = st.text_input(
                    "كلمة مرور جديدة (اتركها فارغة دون تغيير)",
                    type="password",
                    key=f"user_password_{selected_user_id}",
                )
                if st.form_submit_button(
                    "حفظ المستخدم", disabled=not is_admin
                ):
                    username_is_current = (
                        selected_user["username"] == authenticated["username"]
                    )
                    con = connect()
                    remaining_admins = con.execute(
                        """
                        SELECT COUNT(*) FROM users
                        WHERE role='admin' AND active=1 AND id!=?
                        """,
                        (selected_user_id,),
                    ).fetchone()[0]
                    con.close()
                    if username_is_current and (
                        not edited_active or edited_role != "admin"
                    ):
                        st.error("لا يمكنك إيقاف حسابك أو سحب صلاحية المدير منه.")
                    elif (
                        selected_user["role"] == "admin"
                        and selected_user["active"]
                        and (not edited_active or edited_role != "admin")
                        and remaining_admins == 0
                    ):
                        st.error("يجب إبقاء مدير نظام نشط واحد على الأقل.")
                    elif reset_password and len(reset_password) < 12:
                        st.error("يجب أن تتكون كلمة المرور من 12 حرفًا على الأقل.")
                    elif not edited_display_name.strip():
                        st.error("الاسم الظاهر مطلوب.")
                    elif edited_role != "admin" and edited_project_id is None:
                        st.error("اختر مشروعًا لهذا الحساب قبل الحفظ.")
                    else:
                        project_id_to_save = (
                            int(edited_project_id)
                            if edited_role != "admin" and edited_project_id is not None
                            else None
                        )
                        con = connect()
                        if reset_password:
                            con.execute(
                                """
                                UPDATE users SET display_name=?,role=?,active=?,
                                    password_hash=?,project_id=? WHERE id=?
                                """,
                                (
                                    edited_display_name.strip(),
                                    edited_role,
                                    int(edited_active),
                                    hash_password(reset_password),
                                    project_id_to_save,
                                    selected_user_id,
                                ),
                            )
                        else:
                            con.execute(
                                """
                                UPDATE users SET display_name=?,role=?,active=?,
                                    project_id=?
                                WHERE id=?
                                """,
                                (
                                    edited_display_name.strip(),
                                    edited_role,
                                    int(edited_active),
                                    project_id_to_save,
                                    selected_user_id,
                                ),
                            )
                        con.commit()
                        con.close()
                        st.success("تم تحديث المستخدم.")

            users["role"] = users["role"].map(role_titles)
            users["active"] = users["active"].map(
                {1: "نشط", 0: "موقوف", True: "نشط", False: "موقوف"}
            )
            users = users.rename(columns={"project_name": "المشروع"})
            st.dataframe(users, hide_index=True)
            st.caption("تُخزن كلمات المرور بصيغة مشفّرة أحادية الاتجاه ولا تُعرض.")

if is_admin:
    with tab_admin:
        render_admin_page()
else:
    with tab_admin:
        st.info("لوحة الإدارة متاحة لمدير النظام فقط.")


def render_review_page():
    con = connect()
    scope_id = None if is_admin else int(authenticated["project_id"])
    review_tables = [
        ("fuel", "الوقود"),
        ("oils", "الزيوت"),
        ("parts", "القطع والإصلاحات"),
        ("operating_cards", "كارت التشغيل"),
    ]
    review_data = {
        table: read_sql_query(
            f"""
            SELECT * FROM {table}
            WHERE (CAST(? AS BIGINT) IS NULL OR project_id=?)
            ORDER BY date DESC,id DESC
            """,
            con,
            params=(scope_id, scope_id),
        )
        for table, _ in review_tables
    }
    if not any(not frame.empty for frame in review_data.values()):
        st.info(
            "لا توجد حركات مسجلة بعد. أضف حركة من تبويب «تسجيل الحركة» "
            "لتظهر هنا للمراجعة والاعتماد."
        )
    else:
        if not can_review:
            st.info("اعتماد الحركات مخصص للمراجع ومدير النظام.")
        for table, title in review_tables:
            frame = review_data[table]
            if frame.empty:
                continue
            st.subheader(title)
            st.dataframe(frame, hide_index=True, width=1200)
            col1, col2 = st.columns(2)
            record_id = col1.number_input(
                f"رقم سجل {title}", min_value=1, step=1, key=f"id_{table}"
            )
            if col2.button(
                f"اعتماد سجل {title}",
                key=f"approve_{table}",
                disabled=not can_review,
            ):
                if is_admin:
                    cursor = con.execute(
                        f"""
                        UPDATE {table} SET status='approved',approved_by=?
                        WHERE id=?
                        """,
                        (st.session_state.user, int(record_id)),
                    )
                else:
                    cursor = con.execute(
                        f"""
                        UPDATE {table} SET status='approved',approved_by=?
                        WHERE id=? AND project_id=?
                        """,
                        (st.session_state.user, int(record_id), scope_id),
                    )
                con.commit()
                if cursor.rowcount:
                    st.success("تم اعتماد السجل.")
                else:
                    st.error("لم يُعثر على سجل بهذا الرقم.")
    con.close()


if can_review:
    with tab_review:
        render_review_page()
else:
    with tab_review:
        st.info("المراجعة والاعتماد متاحان للمراجع ومدير النظام فقط.")

with tab_reports:
    month = st.text_input("الشهر بصيغة YYYY-MM", value=date.today().strftime("%Y-%m"))
    project_name = st.selectbox("المشروع للتقرير", ["الكل"] + project_options()["name"].tolist())
    report_type = st.selectbox(
        "نوع التقرير",
        ["الملخص الشهري", "الوقود", "الزيوت", "قطع الغيار", "كارت التشغيل"],
    )
    project_id = None if is_admin else int(authenticated["project_id"])
    if is_admin and project_name != "الكل":
        project_id = int(
            project_options().loc[
                project_options()["name"] == project_name, "id"
            ].iloc[0]
        )
    con = connect()
    records = monthly_records(con, month, project_id)
    con.close()
    if report_type == "الملخص الشهري":
        summary = monthly_summary(records)
        if summary.empty:
            st.info(f"لا توجد حركات مسجلة لشهر {month} في النطاق المحدد.")
        else:
            summary = summary.rename(
                columns={
                    "project_name": "المشروع",
                    "equipment_code": "كود المعدة",
                    "equipment_name": "اسم المعدة",
                    "fuel_liters": "وقود (لتر)",
                    "first_meter_reading": "عداد أول الفترة",
                    "last_meter_reading": "عداد آخر الفترة",
                    "meter_distance": "إجمالي العداد",
                    "fuel_efficiency": "متوسط الكفاءة",
                    "oil_cost": "تكلفة الزيوت",
                    "parts_cost": "تكلفة قطع الغيار",
                    "external_repair": "الإصلاحات الخارجية",
                    "operating_total_hours": "إجمالي ساعات الفترة",
                    "working_hours": "ساعات العمل",
                    "repair_hours": "تحت الإصلاح",
                    "standby_hours": "ساعات التوقف",
                    "overtime_hours": "ساعات إضافية",
                    "availability": "التوافر %",
                    "utilization": "الاستخدام %",
                    "known_cost": "إجمالي التكلفة المسجلة",
                }
            )
            summary = summary[
                [
                    "المشروع",
                    "كود المعدة",
                    "اسم المعدة",
                    "وقود (لتر)",
                    "عداد أول الفترة",
                    "عداد آخر الفترة",
                    "إجمالي العداد",
                    "متوسط الكفاءة",
                    "تكلفة الزيوت",
                    "تكلفة قطع الغيار",
                    "الإصلاحات الخارجية",
                    "إجمالي ساعات الفترة",
                    "ساعات العمل",
                    "تحت الإصلاح",
                    "ساعات التوقف",
                    "ساعات إضافية",
                    "التوافر %",
                    "الاستخدام %",
                    "إجمالي التكلفة المسجلة",
                ]
            ]
            st.dataframe(summary, hide_index=True, width=1200)
            st.caption(
                "إجمالي التكلفة المسجلة لا يشمل الوقود لعدم وجود سعر للتر ضمن نموذج الوقود."
            )
            excel_download(summary, f"ملخص_{month}.xlsx", "ملخص")
    else:
        records_key = {
            "الوقود": "الوقود",
            "الزيوت": "الزيوت",
            "قطع الغيار": "قطع الغيار",
            "كارت التشغيل": "كارت التشغيل",
        }[report_type]
        report = records[records_key]
        column_maps = {
            "الوقود": {
                "date": "التاريخ",
                "project_name": "المشروع",
                "equipment_code": "كود المعدة",
                "equipment_name": "اسم المعدة",
                "liters": "اللترات",
                "meter_reading": "قراءة العداد",
                "source": "جهة الصرف",
                "issue_no": "رقم أمر الصرف",
                "supplied_by": "القائم بالتموين",
                "status": "الحالة",
            },
            "الزيوت": {
                "date": "التاريخ",
                "project_name": "المشروع",
                "equipment_code": "كود المعدة",
                "equipment_name": "اسم المعدة",
                "item_type": "نوع الزيت/الشحم",
                "purpose": "الغرض",
                "maintenance_type": "بند الصيانة",
                "source": "جهة الصرف",
                "issue_no": "رقم أمر الصرف",
                "quantity": "الكمية",
                "unit_price": "سعر الوحدة",
                "total": "الإجمالي",
                "status": "الحالة",
            },
            "قطع الغيار": {
                "date": "التاريخ",
                "project_name": "المشروع",
                "equipment_code": "كود المعدة",
                "equipment_name": "اسم المعدة",
                "description": "البيان",
                "source": "جهة الصرف",
                "issue_no": "رقم أمر الصرف",
                "quantity": "العدد",
                "unit_price": "سعر الوحدة",
                "parts_cost": "تكلفة القطع",
                "external_repair": "الإصلاحات الخارجية",
                "status": "الحالة",
            },
            "كارت التشغيل": {
                "date": "التاريخ",
                "project_name": "المشروع",
                "equipment_code": "كود المعدة",
                "equipment_name": "اسم المعدة",
                "total_hours": "إجمالي الساعات",
                "working_hours": "ساعات العمل",
                "repair_hours": "تحت الإصلاح",
                "standby_hours": "ساعات التوقف",
                "overtime_hours": "ساعات إضافية",
                "location": "مكان العمل",
                "maintenance_items": "بنود الصيانة",
                "status": "الحالة",
            },
        }
        display_report = report.rename(columns=column_maps[records_key])
        hidden_columns = [
            "equipment_id",
            "project_id",
        ]
        display_report = display_report.drop(
            columns=hidden_columns, errors="ignore"
        )
        if display_report.empty:
            st.info(
                f"لا توجد حركات «{report_type}» مسجلة لشهر {month} في النطاق المحدد."
            )
        else:
            st.dataframe(display_report, hide_index=True, width=1200)
            excel_download(
                display_report,
                f"{report_type}_{month}.xlsx",
                "تفصيلي",
            )

with tab_print:
    projects = project_options()
    equipment = equipment_options()
    month = st.text_input("شهر النموذج بصيغة YYYY-MM", value=date.today().strftime("%Y-%m"), key="print_month")
    form_type = st.radio("النموذج", ["سولار-بنزين","استهلاكات الزيوت","قطع غيار","كارت تشغيل"], horizontal=True)
    if equipment.empty:
        st.info("لا توجد معدات للطباعة.")
    else:
        eq_id = st.selectbox(
            "المعدة للطباعة",
            equipment["id"].tolist(),
            format_func=lambda value: equipment_label(value, equipment),
            key="print_eq",
        )
        con = connect()
        eq = con.execute(
            "SELECT e.*,p.name project_name FROM equipment e LEFT JOIN projects p ON p.id=e.project_id WHERE e.id=?",
            (eq_id,),
        ).fetchone()
        table_map = {
            "سولار-بنزين": "fuel",
            "استهلاكات الزيوت": "oils",
            "قطع غيار": "parts",
            "كارت تشغيل": "operating_cards",
        }
        table = table_map[form_type]
        df = read_sql_query(
            f"SELECT * FROM {table} WHERE equipment_id=? AND substr(date,1,7)=? ORDER BY date,id",
            con,
            params=(eq_id, month),
        )
        con.close()

        try:
            form_file = build_company_form(form_type, month, eq, df)
        except (ValueError, FileNotFoundError) as exc:
            st.error(str(exc))
        else:
            equipment_file_code = (
                str(eq["equipment_code"]).replace("/", "-").replace("\\", "-")
            )
            st.download_button(
                "تنزيل نموذج Excel للطباعة",
                data=form_file,
                file_name=f"{equipment_file_code}_{form_type}_{month}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            st.caption(
                "افتح الملف في Excel واطبعه؛ إعداد الصفحة والاتجاه ومنطقة الطباعة مأخوذة من نموذج الشركة الأصلي."
            )
