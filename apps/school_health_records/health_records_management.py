"""Health Records Management.

One page, one list. Pick a school year and a quarter (filter or the
previous/next buttons) and the list shows every class of that year with its
priority counts for that quarter. A quarter is simply a date range that is set
in Class Profiles > Quarter Dates, so nothing here depends on fixed dates.
"""
from urllib.parse import parse_qs, urlparse

import dash_bootstrap_components as dbc
import pandas as pd
from dash import callback_context, dcc, html
from dash.dependencies import Input, Output, State
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db
from apps import access
from apps.academic_year import (
    QUARTERS,
    default_quarter,
    ensure_quarter_cycles,
    fmt_period,
    get_current_school_year,
    get_quarter_periods,
    get_school_year_options,
    quarter_option_label,
)
from apps.school_health_records.student_health_records import (
    classify_percentile,
    numeric,
)

PAGE_PATH = "/school_health_records/health_records_management"
RECORDS_PATH = "/school_health_records/student_health_records"
CLASS_PROFILES_PATH = "/class_profiles/class_profiles_management"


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


def risk_level_from_z_score(z_score):
    """Use the same WHO percentile classification as the Reports module."""
    return classify_percentile(numeric(z_score))[1]


def on_page(pathname):
    return bool(pathname) and pathname.rstrip("/") == PAGE_PATH.rstrip("/")


def query_params(search):
    params = parse_qs(urlparse(search or "").query)
    return params.get("year", [None])[0], params.get("quarter", [None])[0]


layout = html.Div([
    html.H2("Health Records Management", className="fw-bold text-primary"),
    html.P(
        "Monitor students' health status through the School Feeding Program, quarter by quarter.",
        className="text-muted",
    ),

    dbc.Row([
        dbc.Col([
            dbc.Label("School Year", className="fw-bold"),
            dbc.Select(id="pem_school_year", options=[], value=None),
        ], md=3, sm=6),
        dbc.Col([
            dbc.Label("Quarter", className="fw-bold"),
            dbc.InputGroup([
                dbc.Button("‹", id="pem_prev", color="secondary", outline=True, n_clicks=0,
                           title="Previous quarter"),
                dbc.Select(id="pem_quarter", options=[], value=None),
                dbc.Button("›", id="pem_next", color="secondary", outline=True, n_clicks=0,
                           title="Next quarter"),
            ]),
        ], md=5, sm=6),
        dbc.Col([
            dbc.Label("Year Level", className="fw-bold"),
            dbc.Select(
                id="pem_grade",
                options=[{"label": "All grades", "value": "all"}]
                        + [{"label": f"Grade {g}", "value": str(g)} for g in range(1, 7)],
                value="all",
            ),
        ], md=2, sm=6),
    ], className="g-3 mb-3 align-items-end"),

    html.Div(id="pem_notice"),
    html.Div(id="pem_cycle_list"),
])


# -----------------------------------------------------------------------------
# School year dropdown (honours ?year= when coming back from a class)
# -----------------------------------------------------------------------------
@app.callback(
    Output("pem_school_year", "options"),
    Output("pem_school_year", "value"),
    Input("url", "pathname"),
    Input("url", "search"),
    State("pem_school_year", "value"),
)
def load_years(pathname, search, current):
    if not on_page(pathname):
        raise PreventUpdate
    options = get_school_year_options()
    valid = [o["value"] for o in options]
    wanted, _ = query_params(search)
    if wanted in valid:
        year = wanted
    elif current in valid:
        year = current
    else:
        year = get_current_school_year()
    return options, year


# -----------------------------------------------------------------------------
# Quarter dropdown + previous / next buttons
# -----------------------------------------------------------------------------
@app.callback(
    Output("pem_quarter", "options"),
    Output("pem_quarter", "value"),
    Input("pem_school_year", "value"),
    Input("pem_prev", "n_clicks"),
    Input("pem_next", "n_clicks"),
    State("pem_quarter", "value"),
    State("url", "search"),
    State("url", "pathname"),
)
def load_quarters(year, _prev, _next, current, search, pathname):
    if not on_page(pathname) or not year:
        raise PreventUpdate

    ensure_quarter_cycles(year)
    periods = get_quarter_periods(year)
    options = [{"label": quarter_option_label(q, periods[q]), "value": q} for q in QUARTERS]

    trigger = callback_context.triggered_id
    index = QUARTERS.index(current) if current in QUARTERS else None

    if trigger == "pem_prev" and index is not None:
        value = QUARTERS[max(0, index - 1)]
    elif trigger == "pem_next" and index is not None:
        value = QUARTERS[min(len(QUARTERS) - 1, index + 1)]
    else:
        # First visit or a different school year: use ?quarter= if present,
        # otherwise the quarter that today falls in.
        _, wanted = query_params(search)
        if wanted and wanted.isdigit() and 1 <= int(wanted) <= len(QUARTERS) and current is None:
            value = QUARTERS[int(wanted) - 1]
        else:
            value = default_quarter(periods)
    return options, value


@app.callback(
    Output("pem_prev", "disabled"),
    Output("pem_next", "disabled"),
    Input("pem_quarter", "value"),
)
def toggle_nav(quarter):
    if quarter not in QUARTERS:
        return True, True
    index = QUARTERS.index(quarter)
    return index == 0, index == len(QUARTERS) - 1


# -----------------------------------------------------------------------------
# The class list for the chosen year + quarter
# -----------------------------------------------------------------------------
@app.callback(
    Output("pem_cycle_list", "children"),
    Output("pem_notice", "children"),
    Input("pem_school_year", "value"),
    Input("pem_quarter", "value"),
    Input("pem_grade", "value"),
    Input("url", "pathname"),
    State("currentuserid", "data"),
)
def render_classes(year, quarter, grade, pathname, userid):
    if not on_page(pathname) or not year or quarter not in QUARTERS:
        raise PreventUpdate

    try:
        start, end = get_quarter_periods(year)[quarter]
        dated = start is not None and end is not None
        if not dated:
            start = end = None

        if dated:
            notice = html.Div(
                f"{quarter}: {fmt_period((start, end))}. Each student's status is taken "
                "from their latest assessment within these dates.",
                className="text-muted small mb-2",
            )
        else:
            notice = dbc.Alert([
                f"Dates for {quarter} of {year} have not been set, so each student's latest "
                "assessment overall is shown. Set them in ",
                dcc.Link("Class Profiles > Quarter Dates", href=CLASS_PROFILES_PATH),
                ".",
            ], color="warning", className="py-2")

        user = access.get_user(userid)
        employee_id = user["employeeid"] if user and user["designation"] == "teacher" else None
        params = [start, start, end, end, year]
        teacher_clause = ""
        if employee_id is not None:
            teacher_clause = "AND sc.employee_id = %s"
            params.append(employee_id)
        grade_clause = ""
        if grade not in (None, "", "all"):
            grade_clause = "AND sc.grade_level = %s"
            params.append(int(grade))

        df = db.getDataFromDB(
            f"""SELECT sc.class_id, sc.grade_level, sc.student_section, t.teacher_name,
                       pe.enrolment_id, lr.z_score
                FROM student_class sc
                LEFT JOIN teacher t ON t.employee_id = sc.employee_id
                LEFT JOIN (program_enrolment pe
                           JOIN student s ON s.student_lrn = pe.student_lrn
                                AND COALESCE(s.student_delete_ind, FALSE) = FALSE)
                       ON pe.class_id = sc.class_id
                      AND COALESCE(pe.enrolment_status, TRUE) = TRUE
                LEFT JOIN LATERAL (
                    SELECT h.z_score
                    FROM health_record h
                    WHERE h.student_lrn = pe.student_lrn
                      AND (%s::date IS NULL OR h.record_date::date >= %s::date)
                      AND (%s::date IS NULL OR h.record_date::date <= %s::date)
                    ORDER BY h.record_date DESC NULLS LAST, h.record_id DESC
                    LIMIT 1
                ) lr ON TRUE
                WHERE sc.school_year = %s
                  AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
                  AND COALESCE(sc.class_archive_ind, FALSE) = FALSE
                  {teacher_clause}
                  {grade_clause}
                ORDER BY sc.grade_level, LOWER(sc.student_section)""",
            params,
            ["class_id", "grade_level", "student_section", "teacher_name",
             "enrolment_id", "z_score"],
        )

        if df is None or df.empty:
            return dbc.Alert("No classes found for this school year and year level.",
                             color="info"), notice

        quarter_no = QUARTERS.index(quarter) + 1
        rows = []
        for class_id, g in df.groupby("class_id", sort=False):
            first = g.iloc[0]
            enrolled = g[g["enrolment_id"].notna()]
            priorities = [risk_level_from_z_score(z) for z in enrolled["z_score"]]
            counts = {p: priorities.count(p) for p in ("High", "Medium", "Low")}
            not_assessed = sum(1 for p in priorities if p is None)

            rows.append(html.Tr([
                html.Td(f"Grade {int(first['grade_level'])}"),
                html.Td(clean_text(first["student_section"]) or "", className="fw-semibold"),
                html.Td(clean_text(first["teacher_name"]) or "No teacher assigned"),
                html.Td(len(enrolled), className="text-center"),
                html.Td(dbc.Badge(counts["High"], color="danger"), className="text-center"),
                html.Td(dbc.Badge(counts["Medium"], color="warning", text_color="dark"),
                        className="text-center"),
                html.Td(dbc.Badge(counts["Low"], color="success"), className="text-center"),
                html.Td(dbc.Badge(not_assessed, color="secondary"), className="text-center"),
                html.Td(dbc.Button("View Students",
                                   href=f"{RECORDS_PATH}/{quarter_no}/{int(class_id)}",
                                   color="primary", outline=True, size="sm"),
                        className="text-end text-nowrap"),
            ]))

        header = html.Thead(html.Tr([
            html.Th("Grade"), html.Th("Section"), html.Th("Teacher"),
            html.Th("Enrolled", className="text-center"),
            html.Th("High", className="text-center"),
            html.Th("Medium", className="text-center"),
            html.Th("Low", className="text-center"),
            html.Th("Not assessed", className="text-center"),
            html.Th("", className="text-end"),
        ]))
        table = dbc.Table([header, html.Tbody(rows)], hover=True, striped=True,
                          responsive=True, className="align-middle mb-0")
        return dbc.Card(dbc.CardBody(table), className="shadow-sm"), notice

    except Exception as exc:
        return dbc.Alert(f"Unable to load classes: {exc}", color="danger"), ""