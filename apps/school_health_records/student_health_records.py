from datetime import date
from functools import lru_cache

from pathlib import Path
from statistics import NormalDist
import math
import pandas as pd

import dash_bootstrap_components as dbc
from dash import ALL, dcc, html, callback_context, no_update
from dash.dependencies import Input, Output, State
from dash.exceptions import PreventUpdate


from app import app
from apps import dbconnect as db
from apps.academic_year import (
    QUARTERS,
    age_months_sql,
    fmt_period,
    get_quarter_periods,
    is_year_ended,
)
from apps.class_profiles.class_profiles_management import get_triggered_component

# Get the directory where this Python file is located
BASE_DIR = Path(__file__).resolve().parent

# WHO BMI-for-age reference files
BOYS_REFERENCE = pd.read_excel(
    BASE_DIR / "bmi-boys-z-who-2007-exp.xlsx"
)

GIRLS_REFERENCE = pd.read_excel(
    BASE_DIR / "bmi-girls-z-who-2007-exp.xlsx"
)
# print("Boys reference:")
# print(BOYS_REFERENCE.head())

# print("Girls reference:")
# print(GIRLS_REFERENCE.head())

PATH_PREFIX = "/school_health_records/student_health_records/"
BACK_PATH = "/school_health_records/health_records_management"

# ---------------------------------------------------------------------------
# Input limits. Height and weight are numeric(5,2) and BMI is numeric(4,2) in
# health_record, so every value is kept well inside those limits.
# ---------------------------------------------------------------------------
HEIGHT_MIN_CM, HEIGHT_MAX_CM = 50, 250
WEIGHT_MIN_KG, WEIGHT_MAX_KG = 5, 200
BMI_MIN, BMI_MAX = 8, 60
NOTE_MAX = 70                      # dietary_restrictions and allergy are varchar(70)
NOTE_EXTRA_CHARS = set(" .,'-/()")


def parse_route(pathname):
    """Route: /school_health_records/student_health_records/<quarter_no>/<class_id>
    where quarter_no is 1-4 (1st to 4th Quarter) of the class's school year."""
    if not pathname or not pathname.startswith(PATH_PREFIX):
        return None, None
    parts = pathname.rstrip("/").split("/")
    if len(parts) < 2 or not parts[-1].isdigit() or not parts[-2].isdigit():
        return None, None
    return int(parts[-2]), int(parts[-1])


def parse_cycle_id(pathname):
    return parse_route(pathname)[0]


def quarter_context(pathname):
    """School year, quarter and its configured dates for the open page (or None)."""
    quarter_no, class_id = parse_route(pathname)
    if class_id is None or quarter_no is None or not 1 <= quarter_no <= len(QUARTERS):
        return None
    df = db.getDataFromDB(
        """SELECT school_year FROM student_class
           WHERE class_id = %s AND COALESCE(class_delete_ind, FALSE) = FALSE""",
        [class_id], ["school_year"])
    if df is None or df.empty:
        return None
    year = clean_text(df.iloc[0]["school_year"])
    quarter = QUARTERS[quarter_no - 1]
    start, end = get_quarter_periods(year)[quarter]
    if start is None or end is None:
        start = end = None
    return {"year": year, "quarter": quarter, "quarter_no": quarter_no,
            "class_id": class_id, "start": start, "end": end}


def default_record_date(ctx):
    """Today, kept inside the quarter's dates when they are set."""
    today = date.today()
    if ctx and ctx["start"] and ctx["end"]:
        today = min(max(today, ctx["start"]), ctx["end"])
    return today.isoformat()



def clean(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def clean_text(value):
    value = clean(value)
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def full_name(last, first, middle=None):
    name = f"{clean_text(last) or ''}, {clean_text(first) or ''}".strip(", ")
    middle = clean_text(middle)
    return f"{name} {middle}" if middle else name


def numeric(value):
    try:
        if value is None or str(value).strip() == "":
            return None
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


# Place the two WHO Excel reference files in this same folder:
#   bmi-boys-z-who-2007-exp.xlsx
#   bmi-girls-z-who-2007-exp.xlsx
WHO_REFERENCE_DIR = Path(__file__).resolve().parent
WHO_FILES = {
    "Male": WHO_REFERENCE_DIR / "bmi-boys-z-who-2007-exp.xlsx",
    "Female": WHO_REFERENCE_DIR / "bmi-girls-z-who-2007-exp.xlsx",
}


@lru_cache(maxsize=2)
def load_who_reference(sex):
    """Load and cache the WHO 2007 monthly BMI-for-age LMS reference."""
    file_path = WHO_FILES.get(sex)
    if file_path is None or not file_path.exists():
        raise FileNotFoundError(
            f"WHO reference file not found: {file_path}. "
            "Place both WHO Excel files beside student_health_records.py."
        )

    reference = pd.read_excel(file_path)
    # Normalize column names to tolerate minor differences in capitalization.
    reference.columns = [str(column).strip().lower() for column in reference.columns]

    required = {"month", "l", "m", "s"}
    if not required.issubset(reference.columns):
        raise ValueError(
            f"{file_path.name} must contain Month, L, M, and S columns. "
            f"Found: {list(reference.columns)}"
        )

    reference["month"] = pd.to_numeric(reference["month"], errors="coerce")
    return reference.dropna(subset=["month"]).set_index("month")


def valid_who_age_months(age_months):
    """
    Age in completed months, derived in SQL from the student's birthdate
    (nothing age-related is stored). The WHO 2007 BMI-for-age reference spans
    61 through 228 months; students 19 and older use the last row.
    """
    months = numeric(age_months)
    if months is None or months < 61 or months >= 240:
        return None
    return min(228, int(months))


def calculate_bmi_z_score(bmi, age_months, sex):
    """Calculate BMI-for-age Z-score using the WHO LMS method."""
    if bmi is None or bmi <= 0:
        return None

    age_months = valid_who_age_months(age_months)
    if age_months is None or sex not in WHO_FILES:
        return None

    reference = load_who_reference(sex)
    if age_months not in reference.index:
        return None

    row = reference.loc[age_months]
    L, M, S = float(row["l"]), float(row["m"]), float(row["s"])
    if M <= 0 or S <= 0:
        return None

    try:
        if L == 0:
            z_score = math.log(bmi / M) / S
        else:
            z_score = (((bmi / M) ** L) - 1) / (L * S)
        return round(z_score, 2) if math.isfinite(z_score) else None
    except (ValueError, ZeroDivisionError, OverflowError):
        return None


def classify_percentile(z_score):
    """
    Apply the percentile boundaries from the user's supplied table:
    below P5, P5–<P15, P15–P85, and above P85.
    """
    if z_score is None:
        return None, None, None

    percentile = NormalDist().cdf(z_score) * 100

    if percentile < 5:
        category, priority = "Underweight / CED", "High"
    elif percentile < 15:
        category, priority = "Mildly Underweight", "Medium"
    elif percentile <= 85:
        category, priority = "Normal", "Low"
    else:
        category, priority = "Overweight", "Medium"

    return category, priority, round(percentile, 2)


# -----------------------------------------------------------------------------
# Input validation (messages are shown inside the modal, never as pop-ups)
# -----------------------------------------------------------------------------

def message_body(messages):
    """Inline message content: one message as a sentence, several as a list."""
    if len(messages) == 1:
        return messages[0]
    return html.Ul([html.Li(item) for item in messages], className="mb-0")


def modal_error(lrn, content, color="warning"):
    """Keep the modal open and show the message inside it. Other outputs are left alone."""
    return (True, lrn, no_update, content, color, True, *([no_update] * 13))


def measure_value(raw):
    """Return the number as a float, or None if it is not a plain decimal number."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text == "." or text.count(".") > 1:
        return None
    if not all(ch.isdigit() or ch == "." for ch in text):
        return None
    return float(text)


def too_many_decimals(raw):
    text = str(raw).strip()
    return "." in text and len(text.split(".", 1)[1]) > 2


def check_measurements(height_raw, weight_raw):
    """Return (errors, height_cm, weight_kg, bmi). Values are None when there are errors."""
    missing = [label for label, raw in (("Height", height_raw), ("Weight", weight_raw))
               if clean_text(raw) is None]
    if missing:
        return (["Please fill in all required fields. Missing: " + ", ".join(missing) + "."],
                None, None, None)

    errors = []
    h_cm = measure_value(height_raw)
    w_kg = measure_value(weight_raw)

    if h_cm is None:
        errors.append("Height must be a number in centimeters, with no letters or symbols.")
    elif too_many_decimals(height_raw):
        errors.append("Height can have at most 2 decimal places.")
    elif not HEIGHT_MIN_CM <= h_cm <= HEIGHT_MAX_CM:
        errors.append(f"Height must be between {HEIGHT_MIN_CM} and {HEIGHT_MAX_CM} cm.")

    if w_kg is None:
        errors.append("Weight must be a number in kilograms, with no letters or symbols.")
    elif too_many_decimals(weight_raw):
        errors.append("Weight can have at most 2 decimal places.")
    elif not WEIGHT_MIN_KG <= w_kg <= WEIGHT_MAX_KG:
        errors.append(f"Weight must be between {WEIGHT_MIN_KG} and {WEIGHT_MAX_KG} kg.")

    if errors:
        return errors, None, None, None

    bmi = round(w_kg / ((h_cm / 100) ** 2), 2)
    if not BMI_MIN <= bmi <= BMI_MAX:
        return ([f"A height of {h_cm:g} cm and a weight of {w_kg:g} kg give a BMI of {bmi}, "
                 f"which is outside the expected range ({BMI_MIN} to {BMI_MAX}). Check both values."],
                None, None, None)
    return [], h_cm, w_kg, bmi


def check_assessment_date(record_date, ctx, today=None):
    """Return (errors, assessed_on). The date must be real, not in the future, and in the quarter."""
    if clean_text(record_date) is None:
        return ["Select an assessment date."], None
    try:
        assessed_on = date.fromisoformat(str(record_date)[:10])
    except ValueError:
        return ["Assessment date must be a valid date."], None

    errors = []
    today = today or date.today()
    if assessed_on > today:
        errors.append("Assessment date cannot be in the future.")
    if ctx and ctx["start"] and ctx["end"] and not ctx["start"] <= assessed_on <= ctx["end"]:
        errors.append(
            f"For {ctx['quarter']}, the assessment date must be between "
            f"{fmt_period((ctx['start'], ctx['end']))}. Use the quarter buttons on the "
            "class page to record into another quarter."
        )
    return errors, assessed_on


def check_note(label, raw):
    """Optional text field: letters, spaces, and common punctuation, up to 70 characters."""
    text = clean_text(raw)
    if text is None:
        return []
    if len(text) > NOTE_MAX:
        return [f"{label} must be {NOTE_MAX} characters or fewer."]
    if not all(ch.isalpha() or ch in NOTE_EXTRA_CHARS for ch in text):
        return [f"{label} may only contain letters, spaces, and . , ' - / ( )."]
    if not any(ch.isalpha() for ch in text):
        return [f"{label} must contain at least one letter."]
    return []


def check_student_for_who(age_months, sex):
    """Return a message if the student cannot be assessed against the WHO reference, else None."""
    if age_months is None:
        return ("This student has no birthdate on file. Add it in Student Details first; "
                "age is calculated from it.")
    if valid_who_age_months(age_months) is None:
        return ("Students must be 5 to 19 years old for the WHO BMI-for-age reference. "
                "Check the birthdate in Student Details.")
    if sex not in WHO_FILES:
        return "Student sex must be Male or Female in Student Details before a Z-score can be calculated."
    return None


# App Layout
layout = html.Div(
    [
        dcc.Store(id="pemp_refresh", data=0),
        dcc.Store(id="pemp_cycle_id", data=None),
        dcc.Store(id="pemp_health_lrn", data=None),
        dcc.Store(id="pemp_history_refresh", data=0),
        dcc.Store(id="pemp_pending_delete", data=None),
        dcc.ConfirmDialog(id="pemp_confirm_delete",
                          message="Delete this health record? This cannot be undone."),

        dbc.Button("← Back to Classes", 
                   id="pemp_back_to_classes", href=BACK_PATH,
                    color="secondary", 
                    outline=True, 
                    size="sm", 
                    className="mb-3"),

        html.H2("Student Health Records", 
                id="pemp_cycle_title",
            className="fw-bold text-primary"),

        html.P("View enrolled students and manage their health assessments.", 
               className="text-muted"),

        dbc.Alert(id="pemp_page_alert", 
                  is_open=False, 
                  dismissable=True, 
                  duration=5000),   

        dbc.Card([
            dbc.CardHeader(dbc.Row([
                dbc.Col(html.Div(id="pemp_class_heading", className="fw-bold"),
                        className="align-self-center"),
                dbc.Col([
                    dbc.Button("‹ Previous quarter", id="pemp_prev_q", color="secondary",
                               outline=True, size="sm"),
                    dbc.Button("Next quarter ›", id="pemp_next_q", color="secondary",
                               outline=True, size="sm"),
                ], width="auto", className="d-flex gap-2"),
            ], className="align-items-center g-2")),
            dbc.CardBody(html.Div(id="pemp_student_list")),
        ], className="shadow-sm mb-3"),

    dbc.Modal(
        [
        dbc.ModalHeader(
            dbc.ModalTitle("Student Health Assessment", 
                           id="pemp_health_title")
                           ),
        dbc.ModalBody(
            [
            dbc.Alert(id="pemp_health_alert", 
                      is_open=False, 
                      dismissable=True),
            dbc.Row(
                [
                dbc.Col(
                    [dbc.Label("Assessment Date", 
                               className="fw-bold"),

                         dcc.DatePickerSingle(id="pemp_record_date", 
                                              date=date.today(),
                                              display_format="YYYY-MM-DD")
                                              ], 
                                              md=6),

                dbc.Col(
                    [
                        dbc.Label("BMI (kg/m²)", 
                                  className="fw-bold"),
                         dbc.Input(id="pemp_bmi", 
                                   type="number", 
                                   disabled=True,
                                   placeholder="Calculated from height and weight")
                                   ], 
                                   md=6),
            ], 
            className="mb-3"),

            dbc.Row(
                [
                dbc.Col(
                    [dbc.Label("Height (cm)", 
                               className="fw-bold"),

                         dbc.Input(id="pemp_height", 
                                   type="number", 
                                   min=1, 
                                   step="any",
                                   placeholder="Enter height in centimeters")
                                   ], 
                                   md=6),

                dbc.Col(
                    [
                        dbc.Label("Weight (kg)", className="fw-bold"),
                         dbc.Input(id="pemp_weight", 
                                   type="number", 
                                   min=0.1, 
                                   step="any",
                                   placeholder="Enter weight in kilograms")
                                   ], 
                                   md=6),
            ], 
            className="mb-2"),

            dbc.Alert(id="pemp_bmi_explanation", color="info", className="py-2"),
            
            dbc.Row(
                [
                dbc.Col(
                    [
                        dbc.Label("Nutritional Status (calculated)", 
                                  className="fw-bold"),

                         dbc.Input(id="pemp_nutritional_status", 
                                   disabled=True)
                                   ], 
                                   md=6),

                dbc.Col(
                    [
                        dbc.Label("Risk Status (calculated)", 
                                  className="fw-bold"),
                         dbc.Input(id="pemp_risk_status", 
                                   disabled=True)
                                   ], 
                                   md=6),

            ], 
            className="mb-3"),

            dbc.Row([
                dbc.Col([
                    dbc.Label("BMI-for-age Z-score (WHO)", className="fw-bold"),
                    dbc.Input(id="pemp_z_score", type="number", disabled=True,
                              placeholder="Calculated from BMI, age, and sex")
                ], md=6),
                dbc.Col([
                    dbc.Label("Percentile", className="fw-bold"),
                    dbc.Input(id="pemp_percentile", type="number", disabled=True,
                              placeholder="Calculated percentile")
                ], md=6),
            ], className="mb-3"),

            dbc.Label("Priority Level (calculated)", className="fw-bold"),
            dbc.Input(id="pemp_priority", disabled=True, className="mb-3"),

            dbc.Row(
                [
                dbc.Col(
                    [
                        dbc.Label("Dietary Restrictions"),
                         dbc.Input(id="pemp_dietary", maxLength=70)
                         ], 
                         md=6),

                dbc.Col(
                    [dbc.Label("Allergy"),
                         dbc.Input(id="pemp_allergy", maxLength=70)
                         ], 
                         md=6),

            ], 
            className="mb-3"),

# To fix percentile calculation
            #dbc.Label("Percentile", className="fw-bold"),

            #dbc.Input(id="pemp_z_score", disabled=True,
                      #placeholder="Requires pediatric age/sex reference standards"),

            #dbc.FormText("A valid BMI-for-age Z-score cannot be calculated from the adult BMI chart. WHO child growth reference data must be configured first."),
            
            html.Hr(),
            
            html.H6("Previous Assessments", className="fw-bold"),
            
            html.Div(id="pemp_health_history"),
        ]
        ),
        
        dbc.ModalFooter(
            [
            dbc.Button("Cancel", id="pemp_health_cancel",
                       color="secondary", outline=True),
            dbc.Button("Save Health Record", id="pemp_health_save",
                       color="success", outline=True),
        ]
        ),
    ], 
    id="pemp_health_modal", 
    is_open=False, 
    size="lg", 
    centered=True),
]
)


NAV_OFF = (BACK_PATH, "#", True, "#", True)


@app.callback(
    [Output("pemp_cycle_title", "children"),
     Output("pemp_class_heading", "children"),
     Output("pemp_student_list", "children"),
     Output("pemp_back_to_classes", "href"),
     Output("pemp_prev_q", "href"),
     Output("pemp_prev_q", "disabled"),
     Output("pemp_next_q", "href"),
     Output("pemp_next_q", "disabled")],
    [Input("url", "pathname"), Input("pemp_refresh", "data")],
)
def render_selected_class(pathname, _refresh):
    quarter_no, class_id = parse_route(pathname)
    if quarter_no is None or class_id is None:
        raise PreventUpdate

    ctx = quarter_context(pathname)
    class_info = db.getDataFromDB(
        """SELECT sc.grade_level, sc.student_section, t.teacher_name
           FROM student_class sc
           LEFT JOIN teacher t ON t.employee_id = sc.employee_id
           WHERE sc.class_id = %s
             AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
             AND COALESCE(sc.class_archive_ind, FALSE) = FALSE""",
        [class_id], ["grade_level", "student_section", "teacher_name"])

    if ctx is None or class_info is None or class_info.empty:
        return ("Class Not Found", "",
                dbc.Alert("This class or quarter does not exist.", color="warning"),
                *NAV_OFF)

    row = class_info.iloc[0]
    class_title = f"Grade {int(row['grade_level'])} - {clean_text(row['student_section']) or ''}"
    teacher = clean_text(row["teacher_name"]) or "No teacher assigned"
    period = fmt_period((ctx["start"], ctx["end"]))
    quarter_text = f"{ctx['year']} · {ctx['quarter']}" + (f" ({period})" if period else "")
    heading = html.Div([
        html.H5(class_title, className="fw-bold mb-1"),
        html.Small(f"{quarter_text} · Teacher: {teacher}", className="text-muted"),
    ])

    notice = None
    if period is None:
        notice = dbc.Alert(
            f"Dates for {ctx['quarter']} have not been set (Class Profiles > Quarter Dates), "
            "so each student's latest assessment overall is shown.",
            color="warning", className="py-2")

    base = f"{PATH_PREFIX}"
    back = f"{BACK_PATH}?year={ctx['year']}&quarter={quarter_no}"
    return ("Student Health Records", heading,
            html.Div([notice, load_students(class_id, ctx["start"], ctx["end"])]),
            back,
            f"{base}{quarter_no - 1}/{class_id}", quarter_no <= 1,
            f"{base}{quarter_no + 1}/{class_id}", quarter_no >= len(QUARTERS))


PRIORITY_COLORS = {"High": "danger", "Medium": "warning", "Low": "success"}


def load_students(class_id, start=None, end=None):
    """Enrolled students with their status for the quarter (start..end)."""
    df = db.getDataFromDB(
        """SELECT s.student_lrn, s.student_last_name, s.student_first_name,
                  s.student_middle_name, s.student_sex::text, pe.enrolment_id,
                  (SELECT COUNT(*) FROM health_record hr
                    WHERE hr.student_lrn = s.student_lrn) AS health_count,
                  lr.nutritional_status AS latest_status,
                  lr.z_score AS latest_z,
                  lr.record_date AS latest_date
           FROM program_enrolment pe
           JOIN student s ON s.student_lrn = pe.student_lrn
           LEFT JOIN LATERAL (
               SELECT h.nutritional_status, h.z_score, h.record_date
               FROM health_record h
               WHERE h.student_lrn = s.student_lrn
                 AND (%s::date IS NULL OR h.record_date::date >= %s::date)
                 AND (%s::date IS NULL OR h.record_date::date <= %s::date)
               ORDER BY h.record_date DESC NULLS LAST, h.record_id DESC
               LIMIT 1
           ) lr ON TRUE
           WHERE pe.class_id = %s
             AND COALESCE(pe.enrolment_status, TRUE) = TRUE
             AND COALESCE(s.student_delete_ind, FALSE) = FALSE
           ORDER BY LOWER(BTRIM(s.student_last_name)), LOWER(BTRIM(s.student_first_name))""",
        [start, start, end, end, class_id],
        ["student_lrn", "last_name", "first_name", "middle_name", "sex", "enrolment_id",
         "health_count", "latest_status", "latest_z", "latest_date"])

    if df is None or df.empty:
        return dbc.Alert("No active students are enrolled in this class yet.", color="light")

    rows = []
    for _, student in df.iterrows():
        lrn = int(student["student_lrn"])
        assessed = clean(student["latest_date"]) is not None
        priority = classify_percentile(numeric(student["latest_z"]))[1]
        priority_cell = (dbc.Badge(priority, color=PRIORITY_COLORS[priority],
                                   text_color="dark" if priority == "Medium" else None)
                         if priority else dbc.Badge("Not assessed", color="secondary"))
        assessed_on = str(clean(student["latest_date"]) or "—")[:10]

        rows.append(html.Tr([
            html.Td(lrn),
            html.Td(full_name(student["last_name"], student["first_name"], student["middle_name"]),
                    className="fw-semibold"),
            html.Td(clean_text(student["sex"]) or "—"),
            html.Td(clean_text(student["latest_status"]) or "No record this quarter"),
            html.Td(priority_cell),
            html.Td(assessed_on),
            html.Td(dbc.Button("View / Add Health Record" if assessed else "Create Health Record",
                               id={"type": "pemp_health_open", "index": lrn},
                               color="info" if assessed else "success",
                               outline=True, size="sm", n_clicks=0)),
        ]))
    return dbc.Table([
        html.Thead(html.Tr([html.Th("LRN"), html.Th("Student"), html.Th("Sex"),
                            html.Th("Nutritional Status (this quarter)"),
                            html.Th("Priority (this quarter)"), html.Th("Assessed On"),
                            html.Th("Health Profile")])),
        html.Tbody(rows),
    ], hover=True, responsive=True, size="sm", className="mb-0 align-middle")


def build_history(lrn):
    """Previous-assessments table (newest first) with a Delete button per row."""
    hist = db.getDataFromDB(
        """SELECT record_id, record_date, nutritional_status, risk_status,
                  height, weight, bmi, z_score
           FROM health_record WHERE student_lrn = %s
           ORDER BY record_date DESC NULLS LAST, record_id DESC""",
        [int(lrn)],
        ["record_id", "record_date", "nutritional", "risk", "height", "weight", "bmi", "z_score"])

    if hist is None or hist.empty:
        return dbc.Alert("No previous assessments for this student.", color="light")

    def cell(value):
        value = clean(value)
        return value if value is not None else "-"

    rows = [html.Tr([
        html.Td(str(clean(h["record_date"]) or "-")),
        html.Td(clean_text(h["nutritional"]) or "-"),
        html.Td(clean_text(h["risk"]) or "-"),
        html.Td(cell(h["height"])),
        html.Td(cell(h["weight"])),
        html.Td(cell(h["bmi"])),
        html.Td(cell(h["z_score"])),
        html.Td(dbc.Button("Delete",
                           id={"type": "pemp_health_delete", "index": int(h["record_id"])},
                           color="danger", outline=True, size="sm", n_clicks=0)),
    ]) for _, h in hist.iterrows()]

    return dbc.Table([
        html.Thead(html.Tr([html.Th(x) for x in
                            ["Date", "Nutritional", "Risk", "Height", "Weight", "BMI", "Z-score", ""]])),
        html.Tbody(rows)], responsive=True, size="sm", bordered=True)


def sync_enrolment_priority(lrn, class_id):
    """Re-derive the class priority from the latest remaining assessment."""
    latest = db.getDataFromDB(
        """SELECT z_score FROM health_record WHERE student_lrn = %s
           ORDER BY record_date DESC NULLS LAST, record_id DESC LIMIT 1""",
        [int(lrn)], ["z_score"])
    priority = None
    if latest is not None and not latest.empty:
        _, priority, _ = classify_percentile(numeric(latest.iloc[0]["z_score"]))
    db.modifyDB(
        """UPDATE program_enrolment SET priority_level = %s
           WHERE student_lrn = %s AND class_id = %s
             AND COALESCE(enrolment_status, TRUE) = TRUE""",
        [priority, int(lrn), int(class_id)])


@app.callback(
    [
        Output("pemp_health_modal", "is_open"),
        Output("pemp_health_lrn", "data"),
        Output("pemp_health_title", "children"),
        Output("pemp_health_alert", "children"),
        Output("pemp_health_alert", "color"),
        Output("pemp_health_alert", "is_open"),
        Output("pemp_record_date", "date"),
        Output("pemp_height", "value"),
        Output("pemp_weight", "value"),
        Output("pemp_bmi", "value"),
        Output("pemp_nutritional_status", "value"),
        Output("pemp_risk_status", "value"),
        Output("pemp_priority", "value"),
        Output("pemp_dietary", "value"),
        Output("pemp_allergy", "value"),
        Output("pemp_z_score", "value"),
        Output("pemp_percentile", "value"),
        Output("pemp_bmi_explanation", "children"),
        Output("pemp_health_history", "children")
        ],

    [
        Input({"type": "pemp_health_open", "index": ALL}, "n_clicks"),
        Input("pemp_health_cancel", "n_clicks"),
        Input("pemp_health_save", "n_clicks"),
        Input("pemp_history_refresh", "data")
        ],

    
    [
        State("url", "pathname"),
        State("pemp_health_lrn", "data"),
        State("pemp_record_date", "date"),
        State("pemp_height", "value"),
        State("pemp_weight", "value"),
        State("pemp_bmi", "value"),
        State("pemp_nutritional_status", "value"),
        State("pemp_risk_status", "value"),
        State("pemp_priority", "value"),
        State("pemp_dietary", "value"),
        State("pemp_allergy", "value")
        ],
    prevent_initial_call=True,
)

def health_modal(_open, _cancel, _save, _history_refresh, pathname, current_lrn, record_date,
                 height, weight, bmi, nutritional, risk, priority, dietary, allergy):
    
    #print("========== SAVE DEBUG ==========")
    #print("TRIGGER:", get_triggered_component())
    #print("SAVE CLICKS:", _save)
    #print("STUDENT LRN:", current_lrn)
    #print("HEIGHT:", height)
    #print("WEIGHT:", weight)
    #print("RECORD DATE:", record_date)
    #print("================================")

    trigger = get_triggered_component()

    if trigger == "pemp_health_cancel":
        return (False, None, no_update, "", "warning", False,
                *([no_update] * 13))

    # A record was deleted: redraw only the history table.
    if trigger == "pemp_history_refresh":
        if current_lrn is None:
            raise PreventUpdate
        return (no_update, no_update, no_update, "Health record deleted.", "success", True,
                *([no_update] * 12), build_history(current_lrn))

    if isinstance(trigger, dict) and trigger.get("type") == "pemp_health_open":

        triggered_value = (
            callback_context.triggered[0].get("value")
            if callback_context.triggered
            else None
        )

        # Prevent the modal from opening when Dash
        # merely detects newly generated health buttons.
        if not triggered_value or triggered_value <= 0:
            raise PreventUpdate      
          
        lrn = int(trigger["index"])
        
        student = db.getDataFromDB(
            """SELECT student_last_name, student_first_name, student_middle_name,
                      student_sex::text
               FROM student WHERE student_lrn = %s""",
            [lrn], ["last_name", "first_name", "middle_name", "sex"])
        
        name = full_name(student.iloc[0]["last_name"], student.iloc[0]["first_name"],
                         student.iloc[0]["middle_name"]) if student is not None and not student.empty else str(lrn)
        
        history = build_history(lrn)

        return (True, lrn, f"Health Assessment - {name}", "", "warning", False,
                default_record_date(quarter_context(pathname)), None, None, None, None, None, None,
                None, None, None, None,
                "Enter height and weight. BMI-for-age Z-score uses the WHO reference and the percentile boundaries supplied for this project. Age is calculated from the student's birthdate.",
                history)

    if trigger == "pemp_health_save":

        ctx = quarter_context(pathname)

        if current_lrn is None or ctx is None:
            raise PreventUpdate
        class_id = ctx["class_id"]

        # Check every input first, so all problems are reported together.
        errors, h_cm, w_kg, calculated_bmi = check_measurements(height, weight)
        date_errors, _ = check_assessment_date(record_date, ctx)
        errors += date_errors
        errors += check_note("Dietary restrictions", dietary)
        errors += check_note("Allergy", allergy)
        if is_year_ended(ctx["year"]):
            errors.append(
                f"Academic year {ctx['year']} has ended; health records can no longer be added."
            )
        if errors:
            return modal_error(current_lrn, message_body(errors))

        student_info = db.getDataFromDB(
            f"""SELECT {age_months_sql('student_birthdate')} AS age_months, student_sex::text
               FROM student WHERE student_lrn = %s""",
            [int(current_lrn)], ["age_months", "sex"]
        )
        if student_info is None or student_info.empty:
            return modal_error(current_lrn, "Student birthdate and sex could not be retrieved.")

        student_age_months = numeric(student_info.iloc[0]["age_months"])
        student_sex = clean_text(student_info.iloc[0]["sex"])
        age_error = check_student_for_who(student_age_months, student_sex)
        if age_error:
            return modal_error(current_lrn, age_error)

        try:
            calculated_z_score = calculate_bmi_z_score(
                calculated_bmi, student_age_months, student_sex
            )
        except (FileNotFoundError, ValueError, OSError) as exc:
            return modal_error(current_lrn, str(exc), "danger")

        category, calculated_priority, calculated_percentile = classify_percentile(
            calculated_z_score
        )
        if category is None:
            return modal_error(
                current_lrn,
                "A WHO BMI-for-age Z-score could not be calculated. Check the student's birthdate, "
                "sex, and WHO reference files.",
            )

        # Priority is calculated from the percentile, not manually selected.
        priority = calculated_priority

        try:
            # Confirm the student is actively enrolled in this class.
            enrol = db.getDataFromDB(
                """SELECT pe.enrolment_id FROM program_enrolment pe
                   JOIN student_class sc ON sc.class_id = pe.class_id
                   WHERE pe.student_lrn = %s AND sc.class_id = %s
                     AND COALESCE(pe.enrolment_status, TRUE) = TRUE
                     AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
                     AND COALESCE(sc.class_archive_ind, FALSE) = FALSE
                   ORDER BY pe.enrolment_id DESC LIMIT 1""",
                [int(current_lrn), class_id], ["enrolment_id"])
            
            if enrol is None or enrol.empty:
                raise ValueError("This student is no longer actively enrolled in this class.")
            
            enrolment_id = int(enrol.iloc[0]["enrolment_id"])
            
            # Guard against double submits: an identical assessment for the
            # same student and date is not inserted a second time.
            already = db.getDataFromDB(
                """SELECT 1 AS found FROM health_record
                   WHERE student_lrn = %s AND record_date::date = %s::date
                     AND height = %s AND weight = %s LIMIT 1""",
                [int(current_lrn), record_date, h_cm, w_kg], ["found"])

            if already is None or already.empty:
                db.modifyDB(
                    """INSERT INTO health_record
                    (student_lrn, record_date, nutritional_status, risk_status,
                     dietary_restrictions, allergy, height, weight, bmi, z_score)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    [int(current_lrn), record_date, category, category,
                     clean_text(dietary), clean_text(allergy), h_cm, w_kg,
                     calculated_bmi, calculated_z_score])
            
            db.modifyDB(
                "UPDATE program_enrolment SET priority_level = %s WHERE enrolment_id = %s",
                [priority, enrolment_id])
            return (False, None, no_update, "", "success", False,
                    *([no_update] * 13))
        except ValueError as exc:
            return modal_error(current_lrn, str(exc))
        except Exception as exc:
            return modal_error(current_lrn, f"Unable to save health record: {exc}", "danger")
    raise PreventUpdate


@app.callback(
    [
        Output("pemp_bmi", "value"),
        Output("pemp_nutritional_status", "value"),
        Output("pemp_risk_status", "value"),
        Output("pemp_priority", "value"),
        Output("pemp_bmi_explanation", "children"),
        Output("pemp_z_score", "value"),
        Output("pemp_percentile", "value"),
    ],
    [
        Input("pemp_height", "value"),
        Input("pemp_weight", "value"),
        Input("pemp_health_lrn", "data"),
    ],
)
def calculate_bmi(height, weight, current_lrn):
    errors, h_cm, w_kg, bmi = check_measurements(height, weight)
    if errors:
        return None, None, None, None, message_body(errors), None, None

    if current_lrn is None:
        return None, None, None, None, "Open a student's health record first.", None, None

    student_info = db.getDataFromDB(
        f"""SELECT {age_months_sql('student_birthdate')} AS age_months, student_sex::text
               FROM student WHERE student_lrn = %s""",
        [int(current_lrn)], ["age_months", "sex"]
    )
    if student_info is None or student_info.empty:
        return None, None, None, None, "Student birthdate and sex could not be retrieved.", None, None

    age_months = numeric(student_info.iloc[0]["age_months"])
    sex = clean_text(student_info.iloc[0]["sex"])
    age_error = check_student_for_who(age_months, sex)
    if age_error:
        return bmi, None, None, None, age_error, None, None

    try:
        z_score = calculate_bmi_z_score(bmi, age_months, sex)
    except (FileNotFoundError, ValueError, OSError) as exc:
        return bmi, None, None, None, str(exc), None, None

    category, priority, percentile = classify_percentile(z_score)
    if category is None:
        return (bmi, None, None, None,
                "A BMI-for-age Z-score could not be calculated. Check birthdate, sex, and WHO reference files.",
                None, None)

    explanation = (
        f"BMI: {bmi} kg/m². BMI-for-age Z-score: {z_score}. "
        f"Estimated percentile: P{percentile}. Nutritional status: {category}. "
        f"Calculated priority: {priority}. Age is calculated from the birthdate."
    )
    return bmi, category, category, priority, explanation, z_score, percentile



@app.callback(
    Output("pemp_refresh", "data"),
    Input("pemp_health_modal", "is_open"),
    State("pemp_refresh", "data"),
    prevent_initial_call=True,
)
def refresh_after_modal_closes(is_open, refresh):
    # The save callback closes the modal only AFTER the database write is done,
    # so refreshing here always sees the new (or deleted) record.
    if is_open:
        raise PreventUpdate
    return (refresh or 0) + 1


@app.callback(
    [
        Output("pemp_confirm_delete", "displayed"),
        Output("pemp_pending_delete", "data"),
        Output("pemp_history_refresh", "data"),
    ],
    [
        Input({"type": "pemp_health_delete", "index": ALL}, "n_clicks"),
        Input("pemp_confirm_delete", "submit_n_clicks"),
    ],
    [
        State("pemp_pending_delete", "data"),
        State("pemp_health_lrn", "data"),
        State("url", "pathname"),
        State("pemp_history_refresh", "data"),
    ],
    prevent_initial_call=True,
)
def delete_health_record(_delete_clicks, _confirm_clicks, pending_id, current_lrn,
                         pathname, history_refresh):
    trigger = get_triggered_component()
    triggered = callback_context.triggered
    # Ignore delete buttons that were just (re)rendered with n_clicks = 0.
    if trigger is None or not triggered or not triggered[0].get("value"):
        raise PreventUpdate

    if isinstance(trigger, dict) and trigger.get("type") == "pemp_health_delete":
        return True, int(trigger["index"]), no_update

    if trigger == "pemp_confirm_delete":
        _, class_id = parse_route(pathname)
        if pending_id is None or current_lrn is None or class_id is None:
            raise PreventUpdate
        db.modifyDB(
            "DELETE FROM health_record WHERE record_id = %s AND student_lrn = %s",
            [int(pending_id), int(current_lrn)])
        sync_enrolment_priority(current_lrn, class_id)
        return False, None, (history_refresh or 0) + 1

    raise PreventUpdate


# Disable "Save" the instant it is clicked (in the browser, no server wait) so a
# slow save can't be submitted twice. It re-enables when the modal opens/closes
# or when an error message comes back.
app.clientside_callback(
    """
    function(clicks, isOpen, alertText) {
        const ctx = window.dash_clientside.callback_context;
        const prop = ctx.triggered.length ? ctx.triggered[0].prop_id : "";
        const saving = prop.indexOf("pemp_health_save") === 0;
        // Safety net: never leave the button disabled if no reply re-enables it.
        if (saving && window.dash_clientside && window.dash_clientside.set_props) {
            setTimeout(function () {
                window.dash_clientside.set_props("pemp_health_save", {disabled: false});
            }, 4000);
        }
        return saving;
    }
    """,
    Output("pemp_health_save", "disabled"),
    [
        Input("pemp_health_save", "n_clicks"),
        Input("pemp_health_modal", "is_open"),
        Input("pemp_health_alert", "children"),
    ],
    prevent_initial_call=True,
)