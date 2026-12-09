"""Reports module.  Save as  apps/reports/report.py

Five reports for the School Feeding Program:
  1. Active / Inactive Beneficiaries
  2. High-Priority Beneficiaries
  3. Progress Report (weight, height, BMI, Z-score)
  4. Daily Feeding Attendance
  5. Absenteeism Report

Every report has the same filters (school year, grade level and, for the
date-based reports, a quarter), a "summary by year level" table, a detail
table and a CSV export. Classes belong to a school year only; a quarter is just
a date range (set in Class Profiles > Quarter Dates) that fills in the Period.
"""
import datetime

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import dcc, html, no_update
from dash.dependencies import Input, Output, State
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db
from apps import access
from apps.academic_year import (
    QUARTERS,
    default_quarter,
    default_year_range,
    fmt_period,
    get_current_school_year,
    get_quarter_periods,
    get_school_year_options,
    get_year_range,
)
from apps.school_health_records.student_health_records import (
    classify_percentile,
    numeric,
)

PATH = "/reports/report"
MAX_ROWS_SHOWN = 500          # the screen shows this many rows; the CSV has all of them

# ---------------------------------------------------------------------------
# Rules you can tune
# ---------------------------------------------------------------------------
# Progress report: the WHO "normal" band is P15 to P85, i.e. |Z| <= 1.036.
# A student counts as Improving / Declining when the distance from that band
# changes by at least Z_CHANGE; anything smaller is Stable.
NORMAL_Z = 1.036
Z_CHANGE = 0.25
DEFAULT_MIN_ABSENCES = 5
DEFAULT_MIN_RATE = 80

TABS = [
    ("dashboard", "Overview"),
    ("enrol", "Active / Inactive"),
    ("priority", "High-Priority"),
    ("progress", "Progress"),
    ("feeding", "Daily Feeding Attendance"),
    ("absent", "Absenteeism"),
]

BADGE_COLORS = {
    "Active": "success", "Inactive": "secondary", "Completed": "primary",
    "High": "danger", "Medium": "warning", "Low": "success",
    "Not assessed": "secondary",
    "Improving": "success", "Stable": "secondary", "Declining": "danger",
    "Insufficient data": "light",
    "Received meal": "success", "Absent": "danger", "Not recorded": "secondary",
    "Follow up": "danger", "OK": "success", "No records": "secondary",
}

CHART_COLORS = {
    "Active": "#198754", "Inactive": "#6c757d", "Completed": "#0d6efd",
    "High": "#dc3545", "Other assessed": "#9ec5a8", "Not assessed": "#ced4da",
    "Medium": "#ffc107", "Low": "#6fbf8e",
    "Improving": "#198754", "Stable": "#6c757d", "Declining": "#dc3545",
    "Insufficient data": "#ced4da",
    "Received meal": "#198754", "Absent": "#dc3545",
}


def style_fig(fig, title, height=300):
    fig.update_layout(
        title=dict(text=title, font=dict(size=14)), height=height,
        margin=dict(l=10, r=10, t=40, b=10),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", y=-0.2),
    )
    fig.update_yaxes(gridcolor="#e9ecef")
    fig.update_xaxes(showgrid=False)
    return fig


def stacked_by_grade(summary, cols, title):
    """Stacked bar per year level. The summary's last row is the total, so it is skipped."""
    data = summary.iloc[:-1]
    fig = go.Figure([
        go.Bar(name=c, x=data["Year Level"], y=data[c], marker_color=CHART_COLORS[c])
        for c in cols
    ])
    fig.update_layout(barmode="stack")
    return style_fig(fig, title)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def clean_text(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    value = str(value).strip()
    return value or None


def full_name(last, first, middle=None):
    name = f"{clean_text(last) or ''}, {clean_text(first) or ''}".strip(", ")
    middle = clean_text(middle)
    return f"{name} {middle}" if middle else name


def year_range(school_year):
    """Period for a whole school year: the configured quarter dates, else June 1 to March 31."""
    return get_year_range(school_year)


def parse_date(value, fallback):
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return fallback


def pct(numerator, denominator):
    return (numerator / denominator * 100) if denominator else None


def fmt_pct(value):
    return "—" if value is None or pd.isna(value) else f"{value:.1f}%"


def fmt_num(value, places=2):
    return None if value is None or pd.isna(value) else round(float(value), places)


def fmt_signed(value):
    return "—" if value is None or pd.isna(value) else f"{value:+.2f}"


def grade_label(grade):
    return f"Grade {int(grade)}"


def add_total(summary, label_col, sum_cols, label="All grades"):
    total = {label_col: label}
    for col in sum_cols:
        total[col] = summary[col].sum()
    return pd.concat([summary, pd.DataFrame([total])], ignore_index=True)


def rate_column(summary, present_col, absent_col, out_col="Attendance Rate"):
    denom = summary[present_col] + summary[absent_col]
    rate = (summary[present_col] / denom * 100).where(denom > 0)
    summary[out_col] = rate.map(fmt_pct)
    return summary


# ---------------------------------------------------------------------------
# Shared SQL
# ---------------------------------------------------------------------------
BASE_FROM = """
    FROM program_enrolment pe
    JOIN student s ON s.student_lrn = pe.student_lrn
         AND COALESCE(s.student_delete_ind, FALSE) = FALSE
    JOIN student_class sc ON sc.class_id = pe.class_id
         AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
         AND COALESCE(sc.class_archive_ind, FALSE) = FALSE
    LEFT JOIN teacher t ON t.employee_id = sc.employee_id
"""
NAME_COLS = """s.student_lrn, s.student_last_name, s.student_first_name,
    s.student_middle_name, sc.grade_level, sc.student_section, t.teacher_name"""
NAME_GROUP = NAME_COLS
NAMES = ["lrn", "last", "first", "middle", "grade", "section", "teacher"]
ORDER_STUDENTS = """ORDER BY sc.grade_level, sc.student_section,
    LOWER(BTRIM(s.student_last_name)), LOWER(BTRIM(s.student_first_name))"""
ACTIVE = "COALESCE(pe.enrolment_status, TRUE) = TRUE"


def scope(f):
    """WHERE fragment + params for school year / grade level.
    (Quarter is not a class filter: it only sets the Period dates.)"""
    clauses = ["sc.school_year = %s"]
    params = [f["year"]]
    if f["grade"]:
        clauses.append("sc.grade_level = %s")
        params.append(int(f["grade"]))
    if f.get("employee_id") is not None:
        clauses.append("sc.employee_id = %s")
        params.append(f["employee_id"])
    return " AND ".join(clauses), params


def add_identity(df):
    df["grade"] = pd.to_numeric(df["grade"], errors="coerce").astype(int)
    df["Student"] = [full_name(a, b, c) for a, b, c in zip(df["last"], df["first"], df["middle"])]
    df["Class"] = [f"Grade {g} - {clean_text(s) or ''}" for g, s in zip(df["grade"], df["section"])]
    df["Teacher"] = df["teacher"].map(lambda v: clean_text(v) or "No teacher assigned")
    df["LRN"] = df["lrn"].astype(int).astype(str)
    return df


# ---------------------------------------------------------------------------
# Latest assessment per active student (used by reports 1 and 2)
# ---------------------------------------------------------------------------
def latest_assessments(f):
    """Active students with their most recent health record inside the period (if any)."""
    where, params = scope(f)
    df = db.getDataFromDB(
        f"""SELECT pe.enrolment_id, {NAME_COLS},
                   hr.record_date, hr.height, hr.weight, hr.bmi, hr.z_score,
                   hr.nutritional_status, hr.allergy, hr.dietary_restrictions
            {BASE_FROM}
            LEFT JOIN LATERAL (
                SELECT h.record_date, h.height, h.weight, h.bmi, h.z_score,
                       h.nutritional_status, h.allergy, h.dietary_restrictions
                FROM health_record h
                WHERE h.student_lrn = s.student_lrn
                  AND (%s::date IS NULL OR h.record_date::date >= %s::date)
                  AND (%s::date IS NULL OR h.record_date::date <= %s::date)
                ORDER BY h.record_date DESC NULLS LAST, h.record_id DESC
                LIMIT 1
            ) hr ON TRUE
            WHERE {where} AND {ACTIVE}
            {ORDER_STUDENTS}""",
        [f["start"], f["start"], f["end"], f["end"]] + params,
        ["enrolment_id"] + NAMES + ["record_date", "height", "weight", "bmi", "z_score",
                                    "nutritional", "allergy", "dietary"],
    )
    return df


# ---------------------------------------------------------------------------
# REPORT 1: Active / Inactive beneficiaries
#   Active   = High-priority students (the program's beneficiaries)
#   Inactive = Medium or Low priority students
#   Not assessed = no assessment inside the selected quarter / period
# Students removed from a class (or deleted) are not listed at all.
# ---------------------------------------------------------------------------
STATUSES = ["Active", "Inactive", "Not assessed"]
STATUS_BY_PRIORITY = {"High": "Active", "Medium": "Inactive", "Low": "Inactive"}


def classify_assessment(record_date, z_score):
    """Classify a real, dated assessment only.

    A stored Z-score by itself is not proof that the student was assessed in
    the selected reporting period. Require both an assessment date and a valid
    numeric Z-score; otherwise the student is Not assessed.
    """
    if clean_text(record_date) is None:
        return None, None, None
    z_value = numeric(z_score)
    if z_value is None:
        return None, None, None
    return classify_percentile(z_value)


def assessment_priorities(df):
    """Return priorities using the same dated-assessment rule in every report."""
    if df is None or df.empty:
        return pd.Series(dtype="object", index=getattr(df, "index", None))
    return pd.Series(
        [classify_assessment(d, z)[1]
         for d, z in zip(df["record_date"], df["z_score"])],
        index=df.index,
        dtype="object",
    )


def beneficiary_enrolment_ids(f):
    """Return enrollment IDs whose latest dated assessment in this period is High."""
    latest = latest_assessments(f)
    if latest is None or latest.empty:
        return set()
    levels = assessment_priorities(latest)
    return set(latest.loc[levels == "High", "enrolment_id"].dropna().astype(int))


def beneficiaries_only(df, f):
    """Keep only the exact enrollments classified High in the selected period.

    Match by enrolment_id, not LRN: a student can have more than one enrollment
    or class history, and matching by LRN can incorrectly transfer one class's
    beneficiary status to another enrollment.
    """
    if df is None or df.empty:
        return df.iloc[0:0] if df is not None else df
    high_ids = beneficiary_enrolment_ids(f)
    if not high_ids:
        return df.iloc[0:0]
    if "enrolment_id" not in df.columns:
        raise KeyError("Beneficiary-filtered report query must return enrolment_id")
    return df[df["enrolment_id"].isin(high_ids)].copy()


def report_enrolment(f):
    df = latest_assessments(f)
    if df is None or df.empty:
        return None

    df = add_identity(df)
    df["priority"] = assessment_priorities(df)
    df["Priority"] = df["priority"].fillna("Not assessed")
    df["Status"] = df["priority"].map(STATUS_BY_PRIORITY).fillna("Not assessed")

    counts = df.groupby(["grade", "Status"]).size().unstack(fill_value=0)
    counts.columns.name = None
    for status in STATUSES:
        if status not in counts.columns:
            counts[status] = 0
    counts = counts[STATUSES]
    counts["Total"] = counts.sum(axis=1)
    summary = counts.reset_index()
    summary.insert(0, "Year Level", summary["grade"].map(grade_label))
    summary = summary.drop(columns="grade")
    summary = add_total(summary, "Year Level", STATUSES + ["Total"])

    stats = [
        ("Registered", len(df), "primary"),
        ("Active (High)", int((df["Status"] == "Active").sum()), "success"),
        ("Inactive (Med/Low)", int((df["Status"] == "Inactive").sum()), "secondary"),
        ("Not assessed", int((df["Status"] == "Not assessed").sum()), "warning"),
    ]
    detail = df[["LRN", "Student", "Class", "Teacher", "Priority", "Status"]]
    note = (f"Between {f['start']} and {f['end']}. Active beneficiaries are High-priority students "
            "(below the 5th percentile) on their latest assessment in the period. Inactive are "
            "Medium or Low priority; students with no assessment in the period are Not assessed. "
            "Removed students are not included.")
    return {"detail": detail, "summary": summary, "stats": stats,
            "figure": stacked_by_grade(summary, STATUSES, "Beneficiaries by year level"),
            "title": "Beneficiaries", "badges": ["Status", "Priority"], "note": note}


# ---------------------------------------------------------------------------
# REPORT 2: High-priority beneficiaries
# ---------------------------------------------------------------------------
def report_priority(f):
    df = latest_assessments(f)
    if df is None or df.empty:
        return None

    df = add_identity(df)
    df["z"] = df["z_score"].map(numeric)
    classified = [classify_assessment(d, z)
                  for d, z in zip(df["record_date"], df["z_score"])]
    df["category"] = [c[0] for c in classified]
    df["priority"] = [c[1] for c in classified]
    df["percentile"] = [c[2] for c in classified]
    df["Priority"] = df["priority"].fillna("Not assessed")

    # Summary by year level (all active students, not only the high-priority ones).
    # Missing/out-of-period assessment dates or missing Z-scores remain Not assessed.
    summary = df.groupby("grade").agg(
        Students=("enrolment_id", "count"),
        High=("Priority", lambda s: int((s == "High").sum())),
        **{"Not assessed": ("Priority", lambda s: int((s == "Not assessed").sum()))},
    ).reset_index()
    summary.insert(0, "Year Level", summary["grade"].map(grade_label))
    summary = summary.drop(columns="grade")
    summary = add_total(summary, "Year Level", ["Students", "High", "Not assessed"])
    summary["Assessed"] = summary["Students"] - summary["Not assessed"]
    summary["% High"] = (summary["High"] / summary["Assessed"] * 100).where(summary["Assessed"] > 0).map(fmt_pct)
    chart_df = summary.copy()
    chart_df["Other assessed"] = chart_df["Assessed"] - chart_df["High"]
    figure = stacked_by_grade(chart_df, ["High", "Other assessed", "Not assessed"],
                              "Assessment status by year level")
    summary = summary[["Year Level", "Students", "Assessed", "High", "% High", "Not assessed"]]

    flagged = df[df["Priority"] == "High"].sort_values("z", na_position="last").copy()
    flagged["Nutritional Status"] = flagged["category"]
    flagged["Z-score"] = flagged["z"].map(fmt_num)
    flagged["Percentile"] = flagged["percentile"].map(fmt_num)
    flagged["BMI"] = pd.to_numeric(flagged["bmi"], errors="coerce").map(fmt_num)
    flagged["Last Assessed"] = pd.to_datetime(flagged["record_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    flagged["Allergy"] = flagged["allergy"].map(lambda v: clean_text(v) or "—")
    flagged["Dietary Restrictions"] = flagged["dietary"].map(lambda v: clean_text(v) or "—")

    detail = flagged[["LRN", "Student", "Class", "Nutritional Status", "Z-score",
                      "Percentile", "BMI", "Last Assessed", "Allergy", "Dietary Restrictions"]]
    stats = [
        ("Active students", len(df), "primary"),
        ("Assessed", int(summary["Assessed"].iloc[-1]), "info"),
        ("High priority", int((df["Priority"] == "High").sum()), "danger"),
        ("Not assessed", int((df["Priority"] == "Not assessed").sum()), "secondary"),
    ]
    note = (f"Risk levels use each student's latest assessment between {f['start']} and {f['end']}. "
            "High = below the 5th percentile (Underweight / CED). Students without an assessment "
            "in this period remain Not assessed in the summary and are not listed as High-risk. "
            "Lowest Z-score first.")
    return {"detail": detail, "summary": summary, "stats": stats, "figure": figure,
            "title": "High-priority students", "badges": [], "note": note}


# ---------------------------------------------------------------------------
# REPORT 3: Progress (weight, height, BMI, Z-score)
# ---------------------------------------------------------------------------
def distance_from_normal(z):
    return max(0.0, abs(z) - NORMAL_Z)


def trend_of(first_z, last_z):
    if first_z is None or last_z is None:
        return "Insufficient data"
    d_first, d_last = distance_from_normal(first_z), distance_from_normal(last_z)
    if d_first > 0 and d_last == 0:
        return "Improving"            # moved back into the normal band
    toward = d_first - d_last         # positive = moving toward the normal band
    if toward >= Z_CHANGE:
        return "Improving"
    if toward <= -Z_CHANGE:
        return "Declining"
    return "Stable"


def report_progress(f):
    where, params = scope(f)
    df = db.getDataFromDB(
        f"""SELECT pe.enrolment_id, {NAME_COLS},
                   hr.record_id, hr.record_date, hr.height, hr.weight, hr.bmi, hr.z_score
            {BASE_FROM}
            LEFT JOIN health_record hr
                   ON hr.student_lrn = s.student_lrn
                  AND hr.record_date::date BETWEEN %s AND %s
            WHERE {where} AND {ACTIVE}
            {ORDER_STUDENTS}""",
        [f["start"], f["end"]] + params,
        ["enrolment_id"] + NAMES + ["record_id", "record_date", "height", "weight", "bmi", "z_score"],
    )
    if df is None or df.empty:
        return None

    df = add_identity(df)
    df = beneficiaries_only(df, f)
    if df.empty:
        return None
    for col in ("height", "weight", "bmi", "z_score"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["record_date"] = pd.to_datetime(df["record_date"], errors="coerce")

    rows = []
    for _, g in df.groupby("enrolment_id", sort=False):
        who = g.iloc[0]
        recs = g.dropna(subset=["record_id"]).sort_values(["record_date", "record_id"])
        row = {"grade": who["grade"], "LRN": who["LRN"], "Student": who["Student"],
               "Class": who["Class"], "Trend": "Insufficient data", "z_delta": None}
        if len(recs) >= 2:
            a, b = recs.iloc[0], recs.iloc[-1]
            za = None if pd.isna(a["z_score"]) else float(a["z_score"])
            zb = None if pd.isna(b["z_score"]) else float(b["z_score"])
            row.update({
                "Weight Change": fmt_signed(b["weight"] - a["weight"]),
                "Height Change": fmt_signed(b["height"] - a["height"]),
                "BMI Change": fmt_signed(b["bmi"] - a["bmi"]),
                "Z Change": fmt_signed(None if za is None or zb is None else zb - za),
                "z_delta": None if za is None or zb is None else zb - za,
                "Trend": trend_of(za, zb),
            })
        rows.append(row)

    out = pd.DataFrame(rows)
    # If nobody has 2+ assessments in the period, these columns were never created.
    for col in ["Weight Change", "Height Change", "BMI Change", "Z Change", "z_delta"]:
        if col not in out.columns:
            out[col] = None
    out["z_delta"] = pd.to_numeric(out["z_delta"], errors="coerce")
    order = {"Declining": 0, "Stable": 1, "Improving": 2, "Insufficient data": 3}
    out = out.sort_values(["Trend"], key=lambda s: s.map(order), kind="stable")

    trends = ["Improving", "Stable", "Declining", "Insufficient data"]
    counts = out.groupby(["grade", "Trend"]).size().unstack(fill_value=0)
    counts.columns.name = None
    for t in trends:
        if t not in counts.columns:
            counts[t] = 0
    counts = counts[trends]
    counts["Total"] = counts.sum(axis=1)
    summary = counts.reset_index()
    avg_z = out.groupby("grade")["z_delta"].mean()
    summary["Avg Z Change"] = summary["grade"].map(avg_z).map(fmt_signed)
    summary.insert(0, "Year Level", summary["grade"].map(grade_label))
    summary = summary.drop(columns="grade")
    summary = add_total(summary, "Year Level", trends + ["Total"])
    summary.loc[summary.index[-1], "Avg Z Change"] = fmt_signed(out["z_delta"].mean())

    detail = out[["LRN", "Student", "Class", "Weight Change", "Height Change",
                  "BMI Change", "Z Change", "Trend"]] \
        .rename(columns={"Weight Change": "Weight Change (kg)",
                         "Height Change": "Height Change (cm)",
                         "Z Change": "Z-score Change"}) \
        .fillna("—")
    stats = [(t, int((out["Trend"] == t).sum()), c) for t, c in
             [("Improving", "success"), ("Stable", "secondary"),
              ("Declining", "danger"), ("Insufficient data", "warning")]]
    note = (f"Beneficiaries only (High priority on their latest assessment in the period). "
            f"First vs. latest assessment between {f['start']} and {f['end']}; at least 2 are needed. "
            f"Trend uses the Z-score's distance from the normal band (P15 to P85); "
            f"a change of {Z_CHANGE} or more counts as a real shift. "
            f"Height change is shown for context and does not affect the trend.")
    return {"detail": detail, "summary": summary, "stats": stats,
            "figure": stacked_by_grade(summary, trends, "Progress by year level"),
            "title": "Student progress", "badges": ["Trend"], "note": note}


# ---------------------------------------------------------------------------
# REPORT 4: Daily feeding attendance
# ---------------------------------------------------------------------------
def report_feeding(f):
    where, params = scope(f)
    df = db.getDataFromDB(
        f"""SELECT dl.log_date::date AS log_date, pe.enrolment_id, {NAME_COLS},
                   dl.attendance_status, meals.meal_list
            FROM daily_log dl
            JOIN program_enrolment pe ON pe.enrolment_id = dl.enrolment_id
            JOIN student s ON s.student_lrn = pe.student_lrn
                 AND COALESCE(s.student_delete_ind, FALSE) = FALSE
            JOIN student_class sc ON sc.class_id = pe.class_id
                 AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
            LEFT JOIN teacher t ON t.employee_id = sc.employee_id
            LEFT JOIN LATERAL (
                SELECT string_agg(mpd.meal_category || ': ' || m.meal_name, '; '
                       ORDER BY CASE mpd.meal_category
                                    WHEN 'Vegetables' THEN 1
                                    WHEN 'Meat & Protein' THEN 2
                                    WHEN 'Soup' THEN 3
                                    WHEN 'Fruits / Dessert' THEN 4
                                    ELSE 5 END) AS meal_list
                FROM meal_plan mp
                JOIN meal_plan_details mpd ON mpd.plan_id = mp.plan_id
                JOIN meal m ON m.meal_id = mpd.meal_id
                WHERE mp.plan_delete_ind = FALSE
                  AND mp.effective_date::date = dl.log_date::date
            ) meals ON TRUE
            WHERE {where}
              AND dl.log_date::date BETWEEN %s AND %s
            ORDER BY dl.log_date DESC, sc.grade_level, sc.student_section,
                     LOWER(BTRIM(s.student_last_name)), LOWER(BTRIM(s.student_first_name))""",
        params + [f["start"], f["end"]],
        ["log_date", "enrolment_id"] + NAMES + ["status", "meals"],
    )
    if df is None or df.empty:
        return None

    df = add_identity(df)
    df = beneficiaries_only(df, f)
    if df.empty:
        return None
    df["Status"] = df["status"].map(
        lambda v: "Not recorded" if v is None or pd.isna(v) else ("Received meal" if v else "Absent"))
    df["Date"] = pd.to_datetime(df["log_date"]).dt.strftime("%Y-%m-%d")
    df["Meal Served"] = df["meals"].map(lambda v: clean_text(v) or "No meal plan")
    df["Teacher on Duty"] = df["Teacher"]

    summary = df.groupby("grade").agg(
        Received=("Status", lambda s: int((s == "Received meal").sum())),
        Absent=("Status", lambda s: int((s == "Absent").sum())),
        Days=("Date", "nunique"),
    ).reset_index()
    summary.insert(0, "Year Level", summary["grade"].map(grade_label))
    summary = summary.drop(columns="grade")
    summary = add_total(summary, "Year Level", ["Received", "Absent"])
    summary.loc[summary.index[-1], "Days"] = df["Date"].nunique()
    summary["Days"] = summary["Days"].astype(int)
    summary = rate_column(summary, "Received", "Absent")
    summary = summary.rename(columns={"Days": "Feeding Days", "Received": "Meals Received"})

    received = int((df["Status"] == "Received meal").sum())
    absent = int((df["Status"] == "Absent").sum())
    stats = [
        ("Feeding days", int(df["Date"].nunique()), "primary"),
        ("Meals received", received, "success"),
        ("Absent", absent, "danger"),
        ("Attendance rate", fmt_pct(pct(received, received + absent)), "info"),
    ]
    detail = df[["Date", "LRN", "Student", "Class", "Status", "Meal Served", "Teacher on Duty"]]

    daily = df.groupby(["Date", "Status"]).size().unstack(fill_value=0).sort_index()
    fig = go.Figure()
    for status in ("Received meal", "Absent"):
        if status in daily.columns:
            fig.add_bar(name=status, x=daily.index, y=daily[status], marker_color=CHART_COLORS[status])
    fig.update_layout(barmode="stack")
    fig = style_fig(fig, "Students per feeding day")
    return {"detail": detail, "summary": summary, "stats": stats, "figure": fig,
            "title": "Feeding log", "badges": ["Status"],
            "note": "Beneficiaries only (High priority on their latest assessment in the period). "
                    "Teacher on duty = class teacher."}


# ---------------------------------------------------------------------------
# REPORT 5: Absenteeism
# ---------------------------------------------------------------------------
def report_absent(f):
    where, params = scope(f)
    df = db.getDataFromDB(
        f"""SELECT pe.enrolment_id, {NAME_COLS},
                   COUNT(dl.log_id) FILTER (WHERE dl.attendance_status = TRUE)  AS present,
                   COUNT(dl.log_id) FILTER (WHERE dl.attendance_status = FALSE) AS absent
            {BASE_FROM}
            LEFT JOIN daily_log dl
                   ON dl.enrolment_id = pe.enrolment_id
                  AND dl.log_date::date BETWEEN %s AND %s
            WHERE {where} AND {ACTIVE}
            GROUP BY pe.enrolment_id, {NAME_GROUP}
            {ORDER_STUDENTS}""",
        [f["start"], f["end"]] + params,
        ["enrolment_id"] + NAMES + ["present", "absent"],
    )
    if df is None or df.empty:
        return None

    df = add_identity(df)
    df = beneficiaries_only(df, f)
    if df.empty:
        return None
    df["present"] = df["present"].astype(int)
    df["absent"] = df["absent"].astype(int)
    df["marked"] = df["present"] + df["absent"]
    df["rate"] = (df["present"] / df["marked"] * 100).where(df["marked"] > 0)

    min_abs = f["min_absences"]
    min_rate = f["min_rate"]
    flagged = (df["absent"] >= min_abs) | (df["rate"] < min_rate)
    df["Flag"] = ["Follow up" if fl else ("No records" if m == 0 else "OK")
                  for fl, m in zip(flagged, df["marked"])]

    summary = df.groupby("grade").agg(
        Students=("enrolment_id", "count"),
        Present=("present", "sum"),
        Absent=("absent", "sum"),
        Flagged=("Flag", lambda s: int((s == "Follow up").sum())),
    ).reset_index()
    summary.insert(0, "Year Level", summary["grade"].map(grade_label))
    summary = summary.drop(columns="grade")
    summary = add_total(summary, "Year Level", ["Students", "Present", "Absent", "Flagged"])
    grades = summary.iloc[:-1]
    grade_rate = (grades["Present"] / (grades["Present"] + grades["Absent"]) * 100)
    fig = go.Figure(go.Bar(x=grades["Year Level"], y=grade_rate, marker_color="#198754",
                           text=grade_rate.map(lambda v: "" if pd.isna(v) else f"{v:.1f}%"),
                           textposition="outside"))
    fig.add_hline(y=min_rate, line_dash="dash", line_color="#dc3545",
                  annotation_text=f"{min_rate:g}% flag line", annotation_position="bottom right")
    fig.update_yaxes(range=[0, 110], title="Attendance rate (%)")
    fig = style_fig(fig, "Attendance rate by year level")
    summary = rate_column(summary, "Present", "Absent")
    summary = summary[["Year Level", "Students", "Present", "Absent", "Attendance Rate", "Flagged"]]

    shown = df[df["Flag"] == "Follow up"] if f["flagged_only"] else df
    shown = shown.assign(_flag_rank=(shown["Flag"] != "Follow up").astype(int)) \
                 .sort_values(["_flag_rank", "rate", "absent"], ascending=[True, True, False],
                              na_position="last")
    shown["Present"] = shown["present"]
    shown["Absent"] = shown["absent"]
    shown["Sessions Recorded"] = shown["marked"]
    shown["Attendance Rate"] = shown["rate"].map(fmt_pct)

    detail = shown[["LRN", "Student", "Class", "Teacher", "Present", "Absent",
                    "Sessions Recorded", "Attendance Rate", "Flag"]]
    total_present, total_absent = int(df["present"].sum()), int(df["absent"].sum())
    stats = [
        ("Students", len(df), "primary"),
        ("Overall attendance", fmt_pct(pct(total_present, total_present + total_absent)), "success"),
        ("Total absences", total_absent, "danger"),
        ("Flagged", int((df["Flag"] == "Follow up").sum()), "warning"),
    ]
    note = (f"Beneficiaries only (High priority on their latest assessment in the period). "
            f"Flagged: {min_abs}+ absences or attendance below {min_rate:g}%.")
    return {"detail": detail, "summary": summary, "stats": stats, "figure": fig,
            "title": "Student attendance", "badges": ["Flag"], "note": note}


# ---------------------------------------------------------------------------
# OVERVIEW: quarter-by-quarter statistics for the school year
# ---------------------------------------------------------------------------
def report_dashboard(f):
    """Every quarter of the school year side by side (ignores the Period filter).
    Each quarter uses students' latest assessment inside its own dates; attendance
    counts only that quarter's beneficiaries (High priority)."""
    periods = get_quarter_periods(f["year"])
    dated = [(q, periods[q]) for q in QUARTERS if None not in periods[q]]
    if not dated:
        return None

    where, params = scope(f)
    logs = db.getDataFromDB(
        f"""SELECT dl.log_date::date AS log_date, pe.enrolment_id, dl.attendance_status
            FROM daily_log dl
            JOIN program_enrolment pe ON pe.enrolment_id = dl.enrolment_id
                 AND COALESCE(pe.enrolment_status, TRUE) = TRUE
            JOIN student s ON s.student_lrn = pe.student_lrn
                 AND COALESCE(s.student_delete_ind, FALSE) = FALSE
            JOIN student_class sc ON sc.class_id = pe.class_id
                 AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
                 AND COALESCE(sc.class_archive_ind, FALSE) = FALSE
            WHERE {where} AND dl.log_date::date BETWEEN %s AND %s""",
        params + [min(p[0] for _, p in dated), max(p[1] for _, p in dated)],
        ["log_date", "enrolment_id", "status"],
    )
    if logs is None or logs.empty:
        logs = pd.DataFrame(columns=["log_date", "enrolment_id", "status"])
    else:
        logs["log_date"] = pd.to_datetime(logs["log_date"]).dt.date
        logs["enrolment_id"] = logs["enrolment_id"].astype(int)

    levels = ["High", "Medium", "Low", "Not assessed"]
    rows = []
    for quarter, (start, end) in dated:
        latest = latest_assessments({**f, "start": start, "end": end})
        counts = {k: 0 for k in levels}
        beneficiaries = set()
        enrolled = 0
        if latest is not None and not latest.empty:
            level = assessment_priorities(latest).fillna("Not assessed")
            counts = {k: int((level == k).sum()) for k in levels}
            beneficiaries = set(latest.loc[level == "High", "enrolment_id"].dropna().astype(int))
            enrolled = len(latest)

        sub = logs[(logs["log_date"] >= start) & (logs["log_date"] <= end)
                   & logs["enrolment_id"].isin(beneficiaries)]
        received = int(sub["status"].eq(True).sum())
        absent = int(sub["status"].eq(False).sum())
        rows.append({
            "Quarter": quarter, "Period": fmt_period((start, end)), "Enrolled": enrolled,
            **counts, "Assessed": enrolled - counts["Not assessed"],
            "Feeding Days": int(sub["log_date"].nunique()),
            "Meals Received": received, "Absent": absent,
            "rate": pct(received, received + absent),
        })

    data = pd.DataFrame(rows)
    summary = pd.DataFrame({
        "Quarter": data["Quarter"], "Period": data["Period"],
        "Enrolled": data["Enrolled"], "Assessed": data["Assessed"],
        "Beneficiaries": data["High"],
        "% of Assessed": [fmt_pct(pct(h, a)) for h, a in zip(data["High"], data["Assessed"])],
        "Feeding Days": data["Feeding Days"], "Meals Received": data["Meals Received"],
        "Absent": data["Absent"], "Attendance Rate": data["rate"].map(fmt_pct),
    })

    fig_priority = go.Figure([
        go.Bar(name=c, x=data["Quarter"], y=data[c], marker_color=CHART_COLORS[c])
        for c in levels
    ])
    fig_priority.update_layout(barmode="stack")
    fig_priority = style_fig(fig_priority, "Priority level by quarter")

    pct_high = [pct(h, a) for h, a in zip(data["High"], data["Assessed"])]
    fig_bens = go.Figure(go.Bar(
        x=data["Quarter"], y=data["High"], marker_color=CHART_COLORS["High"],
        text=[f"{h} ({fmt_pct(p)})" for h, p in zip(data["High"], pct_high)],
        textposition="outside"))
    fig_bens = style_fig(fig_bens, "Beneficiaries (High priority) by quarter")
    fig_bens.update_yaxes(rangemode="tozero")

    rates = pd.to_numeric(data["rate"], errors="coerce")
    fig_att = go.Figure(go.Bar(
        x=data["Quarter"], y=rates, marker_color="#198754",
        text=rates.map(lambda v: "" if pd.isna(v) else f"{v:.1f}%"), textposition="outside"))
    fig_att.update_yaxes(range=[0, 110], title="Attendance rate (%)")
    fig_att = style_fig(fig_att, "Beneficiary attendance by quarter")

    seen = data[data["Assessed"] > 0]
    latest_row = (seen if not seen.empty else data).iloc[-1]
    total_received = int(data["Meals Received"].sum())
    total_absent = int(data["Absent"].sum())
    stats = [
        (f"Enrolled ({latest_row['Quarter']})", int(latest_row["Enrolled"]), "primary"),
        (f"Beneficiaries ({latest_row['Quarter']})", int(latest_row["High"]), "danger"),
        ("Meals received", total_received, "success"),
        ("Overall attendance", fmt_pct(pct(total_received, total_received + total_absent)), "info"),
    ]
    note = ("Each quarter uses the latest assessment inside that quarter's configured dates. "
            "High, Medium, Low and Not assessed are classified using the same WHO percentile "
            "function as Health Records Management. Attendance counts only High-priority "
            "enrollments for that quarter. Quarters without dates are not shown; set them in "
            "Class Profiles > Quarter Dates.")
    return {"kind": "dashboard", "detail": summary, "summary": summary, "stats": stats,
            "figures": [fig_priority, fig_bens, fig_att], "title": "By quarter",
            "badges": [], "note": note}


BUILDERS = {
    "dashboard": report_dashboard,
    "enrol": report_enrolment,
    "priority": report_priority,
    "progress": report_progress,
    "feeding": report_feeding,
    "absent": report_absent,
}


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def stat_strip(stats):
    cells = []
    for i, (label, value, color) in enumerate(stats):
        cells.append(html.Div(
            [html.Div(str(value), className=f"fs-4 fw-bold text-{color} lh-1"),
             html.Div(label, className="small text-muted text-uppercase mt-1")],
            className="px-3 text-center" + ("" if i == 0 else " border-start"),
        ))
    return html.Div(cells, className="d-inline-flex align-items-center bg-white rounded-3 shadow-sm border py-2 px-1")


def render_table(df, badge_cols=(), limit=None):
    shown = df if limit is None else df.head(limit)
    header = html.Thead(html.Tr([html.Th(c) for c in shown.columns]))
    rows = []
    for values in shown.itertuples(index=False):
        cells = []
        for col, value in zip(shown.columns, values):
            if value is None or (not isinstance(value, str) and pd.isna(value)):
                value = "—"
            if col in badge_cols and value in BADGE_COLORS:
                color = BADGE_COLORS[value]
                text_color = "dark" if color in ("warning", "light") else None
                cells.append(html.Td(dbc.Badge(value, color=color, text_color=text_color)))
            else:
                text = str(value)
                cells.append(html.Td(text, className="text-nowrap" if len(text) <= 30 else None))
        rows.append(html.Tr(cells))
    return dbc.Table([header, html.Tbody(rows)], hover=True, responsive=True,
                     size="sm", className="align-middle mb-0")


def render_dashboard(result):
    return html.Div([
        stat_strip(result["stats"]),
        dbc.Row([
            dbc.Col(dbc.Card(dbc.CardBody(dcc.Graph(figure=fig, config={"displayModeBar": False})),
                             className="app-card h-100"), lg=4)
            for fig in result["figures"]
        ], className="g-3 mt-1"),
        dbc.Card(dbc.CardBody([
            html.H5(result["title"], className="fw-bold mb-1"),
            html.Div(result["note"], className="text-muted small mb-2"),
            render_table(result["summary"]),
        ]), className="app-card mt-3"),
    ])


def render_result(result):
    if result.get("kind") == "dashboard":
        return render_dashboard(result)
    detail = result["detail"]
    total_rows = len(detail)
    if total_rows == 0:
        detail_body = dbc.Alert("No students match this report.", color="light", className="mb-0")
    else:
        detail_body = render_table(detail, result["badges"], limit=MAX_ROWS_SHOWN)

    detail_header = [html.H5(f"{result['title']} ({total_rows})", className="fw-bold mb-1")]
    if result.get("note"):
        detail_header.append(html.Div(result["note"], className="text-muted small mb-2"))
    if total_rows > MAX_ROWS_SHOWN:
        detail_header.append(html.Div(
            f"Showing the first {MAX_ROWS_SHOWN} of {total_rows} rows. Export CSV for all of them.",
            className="text-muted small mb-2"))

    return html.Div([
        stat_strip(result["stats"]),
        dbc.Card(dbc.CardBody(dbc.Row([
            dbc.Col(dcc.Graph(figure=result["figure"], config={"displayModeBar": False}), lg=7),
            dbc.Col([html.H6("By year level", className="fw-bold"),
                     render_table(result["summary"])], lg=5),
        ], className="g-3 align-items-center")), className="app-card my-3"),
        dbc.Card(dbc.CardBody([*detail_header, detail_body]), className="app-card"),
    ])


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
layout = html.Div([
    dcc.Download(id="rp_download"),

    html.Div(
        html.H2("Reports", className="fw-bold mb-1",
                style={"color": "#073F39", "fontSize": "2rem"}),
        className="mb-3",
    ),

    dbc.Row([
        dbc.Col([dbc.Label("School Year", className="fw-bold"),
                 dbc.Select(id="rp_year", options=[], value=None)], md=3),
        dbc.Col([dbc.Label("Quarter", className="fw-bold"),
                 dbc.Select(id="rp_quarter",
                            options=[{"label": "Whole year", "value": "all"}]
                                    + [{"label": q, "value": q} for q in QUARTERS],
                            value="all")], id="rp_quarter_col", md=2),
        dbc.Col([dbc.Label("Year Level", className="fw-bold"),
                 dbc.Select(id="rp_grade",
                            options=[{"label": "All grades", "value": "all"}]
                                    + [{"label": f"Grade {g}", "value": str(g)} for g in range(1, 7)],
                            value="all")], md=2),
        dbc.Col([dbc.Label("Period", className="fw-bold d-block"),
                 dcc.DatePickerRange(id="rp_dates", display_format="YYYY-MM-DD")],
                id="rp_dates_col", md=3),
        dbc.Col(dbc.Button([html.I(className="bi bi-download me-2"), "Export CSV"],
                           id="rp_export", color="primary", outline=True, n_clicks=0),
                md=2, className="text-md-end"),
    ], className="g-3 align-items-end mb-3"),

    html.Div(id="rp_quarter_hint", className="text-muted small mb-3"),

    html.Div(dbc.Row([
        dbc.Col([dbc.Label("Flag if absences are at least", className="fw-bold"),
                 dbc.Input(id="rp_min_absences", type="number", min=1, step=1,
                           value=DEFAULT_MIN_ABSENCES)], md=3),
        dbc.Col([dbc.Label("or attendance is below (%)", className="fw-bold"),
                 dbc.Input(id="rp_min_rate", type="number", min=1, max=100, step=1,
                           value=DEFAULT_MIN_RATE)], md=3),
        dbc.Col(dbc.Switch(id="rp_flagged_only", label="Flagged students only", value=False),
                md=3, className="d-flex align-items-end"),
    ], className="g-3"), id="rp_opt_absent", className="d-none mb-3"),

    dbc.Tabs([dbc.Tab(label=label, tab_id=key) for key, label in TABS],
             id="rp_tabs", active_tab="dashboard", className="mb-3"),

    html.Div(id="rp_body"),
])


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------
@app.callback(
    Output("rp_year", "options"),
    Output("rp_year", "value"),
    Output("rp_quarter", "value"),
    Input("url", "pathname"),
    State("rp_year", "value"),
)
def rp_load_years(pathname, current):
    if pathname != PATH:
        raise PreventUpdate
    options = get_school_year_options()
    valid = [o["value"] for o in options]
    if current in valid:
        return options, current, no_update
    # First visit: open on the current school year and the quarter today falls in,
    # the same default as Health Records Management.
    year = get_current_school_year()
    return options, year, default_quarter(get_quarter_periods(year))


@app.callback(
    Output("rp_dates", "start_date"),
    Output("rp_dates", "end_date"),
    Output("rp_dates", "initial_visible_month"),
    Output("rp_quarter_hint", "children"),
    Input("rp_year", "value"),
    Input("rp_quarter", "value"),
)
def rp_default_dates(year, quarter):
    """Period follows the school year / quarter, and the calendar opens on it."""
    if not year:
        raise PreventUpdate
    hint = ""
    quarter = None if quarter in (None, "", "all") else quarter
    if quarter:
        start, end = get_quarter_periods(year).get(quarter, (None, None))
        if start is None or end is None:
            start, end = year_range(year)
            hint = (f"Dates for {quarter} of {year} have not been set, so the whole school year "
                    "is shown. Set them in Class Profiles > Quarter Dates.")
    else:
        start, end = year_range(year)
    return start.isoformat(), end.isoformat(), start.isoformat(), hint


@app.callback(
    Output("rp_dates_col", "className"),
    Output("rp_quarter_col", "className"),
    Output("rp_opt_absent", "className"),
    Input("rp_tabs", "active_tab"),
)
def rp_toggle_options(tab):
    # The Overview shows every quarter side by side, so it has no quarter or period.
    dated = "" if tab in ("enrol", "priority", "progress", "feeding", "absent") else "d-none"
    absent = "mb-3" if tab == "absent" else "d-none"
    return dated, dated, absent


def make_filters(year, grade, start, end,
                 min_absences, min_rate, flagged_only, userid):
    default_start, default_end = year_range(year)
    user = access.get_user(userid)
    employee_id = user["employeeid"] if user and user["designation"] == "teacher" else None
    return {
        "employee_id": employee_id,
        "year": year,
        "grade": None if grade in (None, "", "all") else grade,
        "start": parse_date(start, default_start),
        "end": parse_date(end, default_end),
        "min_absences": int(min_absences or DEFAULT_MIN_ABSENCES),
        "min_rate": float(min_rate or DEFAULT_MIN_RATE),
        "flagged_only": bool(flagged_only),
    }


FILTER_INPUTS = [
    Input("rp_year", "value"),
    Input("rp_grade", "value"),
    Input("rp_dates", "start_date"),
    Input("rp_dates", "end_date"),
    Input("rp_min_absences", "value"),
    Input("rp_min_rate", "value"),
    Input("rp_flagged_only", "value"),
    State("currentuserid", "data"),
]


@app.callback(
    Output("rp_body", "children"),
    Input("url", "pathname"),
    Input("rp_tabs", "active_tab"),
    *FILTER_INPUTS,
)
def rp_render(pathname, tab, year, grade, start, end,
              min_absences, min_rate, flagged_only, userid):
    if pathname != PATH or not year or tab not in BUILDERS:
        raise PreventUpdate

    filters = make_filters(year, grade, start, end,
                           min_absences, min_rate, flagged_only, userid)
    try:
        result = BUILDERS[tab](filters)
    except Exception as exc:
        return dbc.Alert(f"Unable to build this report: {exc}", color="danger")

    if result is None:
        hints = {
            "dashboard": " Set the quarter dates in Class Profiles > Quarter Dates.",
            "enrol": "",
        }
        hint = hints.get(tab, " This report only includes beneficiaries (High-priority students) "
                              "in the selected period.")
        return dbc.Alert("No data for the selected filters." + hint, color="info")
    return render_result(result)


@app.callback(
    Output("rp_download", "data"),
    Input("rp_export", "n_clicks"),
    State("rp_tabs", "active_tab"),
    State("rp_year", "value"),
    State("rp_grade", "value"),
    State("rp_dates", "start_date"),
    State("rp_dates", "end_date"),
    State("rp_min_absences", "value"),
    State("rp_min_rate", "value"),
    State("rp_flagged_only", "value"),
    State("currentuserid", "data"),
    prevent_initial_call=True,
)
def rp_export(n_clicks, tab, year, grade, start, end,
              min_absences, min_rate, flagged_only, userid):
    if not n_clicks or not year or tab not in BUILDERS:
        raise PreventUpdate

    filters = make_filters(year, grade, start, end,
                           min_absences, min_rate, flagged_only, userid)
    result = BUILDERS[tab](filters)
    if result is None:
        raise PreventUpdate

    filename = f"{tab}_report_{year}.csv"
    return dcc.send_data_frame(result["detail"].to_csv, filename, index=False)