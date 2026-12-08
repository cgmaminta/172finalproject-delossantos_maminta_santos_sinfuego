import datetime
import json

import dash_bootstrap_components as dbc
import pandas as pd
from dash import ALL, dcc, html, callback_context, no_update
from dash.dependencies import Input, Output, State
from dash.exceptions import PreventUpdate

from app import app
from apps import access
from apps import dbconnect as db
from apps.academic_year import (
    QUARTERS,
    can_reopen_year,
    end_current_school_year,
    ensure_quarter_cycles,
    fmt_date,
    get_current_school_year,
    get_quarter_periods,
    get_school_year_options,
    is_year_ended,
    latest_ended_year,  # >>> ADDED
    next_school_year,
    reopen_last_school_year,
    save_quarter_periods,
)


PAGE_PATH = "/class_profiles/class_profiles_management"


# =============================================================================
# DATABASE HELPERS
# =============================================================================

def get_teacher_options():
    sql = """
        SELECT employee_id, teacher_name
        FROM teacher
        WHERE LOWER(BTRIM(designation)) = 'teacher'
          AND COALESCE(employee_active, FALSE) = TRUE
          AND COALESCE(teacher_delete_ind, FALSE) = FALSE
        ORDER BY teacher_name
    """
    df = db.getDataFromDB(sql, [], ["employee_id", "teacher_name"])

    if df is None or df.empty:
        return []

    return [
        {"label": row["teacher_name"], "value": int(row["employee_id"])}
        for _, row in df.iterrows()
    ]


def get_triggered_component():
    """Return the ID of the component that triggered the current callback."""
    triggered = callback_context.triggered

    if not triggered:
        return None

    component_id = triggered[0]["prop_id"].rsplit(".", 1)[0]

    if component_id.startswith("{"):
        try:
            return json.loads(component_id)
        except json.JSONDecodeError:
            return component_id

    return component_id


# =============================================================================
# PAGE LAYOUT
# =============================================================================

layout = html.Div(
    [
        dcc.Store(id="class_profile_refresh_store", data=0),
        dcc.Store(id="class_year_refresh", data=0),
        dcc.Store(id="pending_delete_class_id", data=None),
        dcc.Store(id="editing_class_id", data=None),

        # Page heading
        html.Div(
            [
                html.H2(
                    "Class Profiles",
                    className="fw-bold text-primary",
                ),
                html.P(
                    "Create and manage classes. Select a class to view its students.",
                    className="text-muted",
                ),
            ],
            className="mb-3",
        ),

        # Page-level alert
        dbc.Alert(
            id="class_page_alert",
            is_open=False,
            dismissable=True,
            duration=6000,
        ),

        # Filters
        dbc.Row(
            [
                dbc.Col(
                    [
                        dbc.Label("Academic Year", className="fw-bold"),
                        dcc.Dropdown(
                            id="class_year_filter",
                            options=[],
                            value=None,
                            clearable=False,
                            searchable=False,
                        ),
                    ],
                    md=3,
                    xs=12,
                ),
                dbc.Col(
                    [
                        dbc.Button(
                            "Change Quarter Dates",
                            id="qd_open_btn",
                            color="secondary",
                            outline=True,
                            n_clicks=0,
                            className="me-2",
                        ),
                        dbc.Button(
                            "End Academic Year",
                            id="end_year_btn",
                            color="warning",
                            outline=True,
                            n_clicks=0,
                            className="me-2",
                        ),
                        dbc.Button(
                            "Reopen Academic Year",
                            id="reopen_year_btn",
                            color="secondary",
                            outline=True,
                            n_clicks=0,
                            disabled=True,
                        ),
                    ],
                    width="auto",
                    className="align-self-end",
                ),
                dbc.Col(
                    html.Div(
                        id="class_year_status",
                        className="text-muted small",
                    ),
                    className="align-self-end pb-2",
                ),
            ],
            className="mb-3 g-3",
        ),

        # Class list container.
        # "Add a Class" sits in the card header; year buttons are beside the filter.
        dbc.Card(
            [
                dbc.CardHeader(
                    dbc.Row(
                        [
                            dbc.Col(
                                html.H5(
                                    "List of Classes",
                                    className="m-0 fw-bold",
                                ),
                                width="auto",
                                className="align-self-center",
                            ),
                            dbc.Col(
                                [
                                    dbc.Button(
                                        "Add a Class",
                                        id="add_class_btn",
                                        color="success",
                                        n_clicks=0,
                                        disabled=False,
                                    ),
                                ],
                                width="auto",
                                className="ms-auto text-end",
                            ),
                        ],
                        className="align-items-center",
                        justify="between",
                    )
                ),
                dbc.CardBody(
                    html.Div(id="class_list_container")
                ),
            ],
            className="shadow-sm",
        ),

        # Create / edit class modal
        dbc.Modal(
            [
                dbc.ModalHeader(
                    dbc.ModalTitle(
                        "Create a Class",
                        id="class_modal_title",
                    )
                ),
                dbc.ModalBody(
                    [
                        dbc.Alert(
                            id="class_alert",
                            is_open=False,
                            dismissable=True,
                            className="mb-3",
                        ),
                        dbc.Row(
                            [
                                dbc.Col(
                                    [
                                        dbc.Label(
                                            "Grade Level",
                                            className="fw-bold",
                                        ),
                                        dbc.Input(
                                            id="class_grade_level",
                                            type="number",
                                            min=1,
                                            max=6,
                                            step=1,
                                            placeholder="e.g. 1",
                                        ),
                                    ],
                                    md=4,
                                ),
                                dbc.Col(
                                    [
                                        dbc.Label(
                                            "Section",
                                            className="fw-bold",
                                        ),
                                        dbc.Input(
                                            id="class_section",
                                            type="text",
                                            maxLength=70,
                                            placeholder="e.g. Sampaguita",
                                        ),
                                    ],
                                    md=8,
                                ),
                            ],
                            className="mb-3",
                        ),
                        dbc.Row(
                            [
                                dbc.Col(
                                    [
                                        dbc.Label(
                                            "Academic Year",
                                            className="fw-bold",
                                        ),
                                        dbc.Input(
                                            id="class_school_year",
                                            type="text",
                                            disabled=True,
                                        ),
                                    ],
                                    md=12,
                                ),
                            ],
                            className="mb-3",
                        ),
                        dbc.Label(
                            "Assigned Teacher",
                            className="fw-bold",
                        ),
                        dcc.Dropdown(
                            id="class_teacher_dropdown",
                            options=[],
                            placeholder="Select Teacher (optional)",
                            clearable=True,
                        ),
                    ]
                ),
                dbc.ModalFooter(
                    [
                        dbc.Button(
                            "Cancel",
                            id="class_modal_cancel_btn",
                            color="secondary",
                            outline=True,
                        ),
                        dbc.Button(
                            "Save Class",
                            id="class_modal_save_btn",
                            color="success",
                        ),
                    ]
                ),
            ],
            id="class_modal",
            is_open=False,
            centered=True,
        ),

        dcc.ConfirmDialog(
            id="confirm_delete_class",
            message=(
                "Delete this class? It will be removed from the class list, "
                "but its database record and enrolment history will be retained."
            ),
        ),

        dcc.ConfirmDialog(
            id="reopen_year_confirm",
            message=(
                "Reopen the most recently ended academic year?\n\n"
                "The following academic year will be removed, along with its "
                "classes. This is only allowed while that year has no enrolled "
                "students."
            ),
        ),

        dcc.Store(id="end_year_expected", data=None),
        dbc.Modal(
            [
                dbc.ModalHeader(dbc.ModalTitle("End academic year")),
                dbc.ModalBody(
                    [
                        html.Div(id="end_year_body"),
                        dbc.Label(
                            id="end_year_prompt",
                            html_for="end_year_confirm_text",
                            className="fw-bold mt-3",
                        ),
                        dbc.Input(
                            id="end_year_confirm_text",
                            type="text",
                            autoComplete="off",
                        ),
                    ]
                ),
                dbc.ModalFooter(
                    [
                        dbc.Button(
                            "Cancel",
                            id="end_year_cancel_btn",
                            color="secondary",
                            outline=True,
                            n_clicks=0,
                        ),
                        dbc.Button(
                            "End Academic Year",
                            id="end_year_confirm_btn",
                            color="danger",
                            disabled=True,
                            n_clicks=0,
                        ),
                    ]
                ),
            ],
            id="end_year_modal",
            is_open=False,
            centered=True,
        ),

        # Quarter start / end dates for the selected academic year
        dbc.Modal(
            [
                dbc.ModalHeader(dbc.ModalTitle(id="qd_title")),
                dbc.ModalBody(
                    [
                        dbc.Alert(
                            id="qd_alert",
                            is_open=False,
                            dismissable=True,
                        ),
                        html.P(
                            "Set when each quarter starts and ends for this "
                            "academic year. Health assessments, the Health "
                            "Records page and Reports use these dates. "
                            "Quarters must not overlap.",
                            className="text-muted small",
                        ),
                        dbc.Row(
                            [
                                dbc.Col(md=4),
                                dbc.Col(dbc.Label("Start", className="fw-bold"), md=4),
                                dbc.Col(dbc.Label("End", className="fw-bold"), md=4),
                            ],
                            className="mb-1",
                        ),
                        *[
                            dbc.Row(
                                [
                                    dbc.Col(
                                        html.Div(q, className="fw-semibold"),
                                        md=4,
                                        className="align-self-center",
                                    ),
                                    dbc.Col(dbc.Input(id=f"qd_start_{i}", type="date"), md=4),
                                    dbc.Col(dbc.Input(id=f"qd_end_{i}", type="date"), md=4),
                                ],
                                className="mb-2",
                            )
                            for i, q in enumerate(QUARTERS, 1)
                        ],
                    ]
                ),
                dbc.ModalFooter(
                    [
                        dbc.Button(
                            "Close",
                            id="qd_cancel_btn",
                            color="secondary",
                            outline=True,
                            n_clicks=0,
                        ),
                        dbc.Button(
                            "Save Dates",
                            id="qd_save_btn",
                            color="success",
                            n_clicks=0,
                        ),
                    ]
                ),
            ],
            id="qd_modal",
            is_open=False,
            centered=True,
        ),
    ]
)


# =============================================================================
# CALLBACK: ACADEMIC-YEAR DROPDOWN
# =============================================================================

@app.callback(
    [
        Output("class_year_filter", "options"),
        Output("class_year_filter", "value"),
    ],
    [
        Input("url", "pathname"),
        Input("class_year_refresh", "data"),
    ],
    [
        State("class_year_filter", "value"),
    ],
)
def populate_year_filter(pathname, _year_refresh, current_value):
    if not pathname or pathname.rstrip("/") != PAGE_PATH.rstrip("/"):
        raise PreventUpdate

    options = get_school_year_options()
    valid = {item["value"] for item in options}
    trigger = get_triggered_component()

    if trigger == "class_year_refresh" or current_value not in valid:
        value = get_current_school_year()
    else:
        value = current_value

    return options, value


# =============================================================================
# CALLBACK: YEAR STATUS AND WHICH BUTTONS ARE AVAILABLE
# =============================================================================

def is_principal(userid):
    user = access.get_user(userid)
    return user is not None and user["designation"] == "principal"


@app.callback(
    [
        Output("class_year_status", "children"),
        Output("add_class_btn", "disabled"),
        Output("end_year_btn", "disabled"),
        Output("end_year_btn", "title"),
        Output("reopen_year_btn", "disabled"),
        Output("reopen_year_btn", "title"),
        Output("qd_open_btn", "style"),
    ],
    [
        Input("class_year_filter", "value"),
        Input("class_year_refresh", "data"),
        Input("currentuserid", "data"),
    ],
)
def update_year_controls(selected_year, _year_refresh, userid):
    current = get_current_school_year()
    selected = selected_year or current
    ended = is_year_ended(selected)

    status = (
        f"Academic year {selected} has ended. Its classes are view-only."
        if ended
        else ""
    )

    user = access.get_user(userid)
    principal = user is not None and user.get("designation") == "principal"
    is_teacher = user is not None and user.get("designation") == "teacher"
    quarter_button_style = {"display": "none"} if is_teacher else {}

    # Only the principal can end a year, and only the current year can be ended.
    if not principal:
        end_disabled, hint = True, "Only the principal can end an academic year."
    elif selected != current:
        end_disabled, hint = True, f"Select {current} (the current year) to end it."
    else:
        end_disabled, hint = False, f"End academic year {current}"

    # >>> CHANGED: Reopen always applies to the most recently ended year, so it no
    # longer depends on which year is selected in the dropdown.
    latest_ended = latest_ended_year()

    if not principal:
        reopen_disabled, reopen_hint = True, "Only the principal can reopen an academic year."
    elif latest_ended is None:
        reopen_disabled, reopen_hint = True, "No academic year has been ended yet."
    elif not can_reopen_year(latest_ended):
        reopen_disabled = True
        reopen_hint = (
            f"{latest_ended} cannot be reopened because the following "
            "academic year is not the open one."
        )
    else:
        reopen_disabled, reopen_hint = False, f"Reopen academic year {latest_ended}"

    can_create_class = access.can_add_class(user)
    return (status, (not can_create_class or ended), end_disabled, hint,
            reopen_disabled, reopen_hint, quarter_button_style)


# =============================================================================
# CALLBACK: END ACADEMIC YEAR (principal only, typed confirmation)
# =============================================================================

def end_year_summary(year):
    """What the principal is about to do, plus warnings about unfinished business."""
    counts = db.getDataFromDB(
        """
        SELECT COUNT(DISTINCT sc.class_id) AS classes,
               COUNT(pe.enrolment_id)       AS students
        FROM student_class sc
        LEFT JOIN program_enrolment pe
               ON pe.class_id = sc.class_id
              AND COALESCE(pe.enrolment_status, TRUE) = TRUE
        WHERE sc.school_year = %s
          AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
        """,
        [year],
        ["classes", "students"],
    )
    has = counts is not None and not counts.empty
    classes = int(counts.iloc[0]["classes"]) if has else 0
    students = int(counts.iloc[0]["students"]) if has else 0

    items = [
        html.Li(
            f"{year} becomes read-only: classes, enrolments, attendance, health "
            "records and quarter dates can no longer be added, edited or deleted. "
            "They stay viewable and in reports."
        ),
        html.Li(
            f"{next_school_year(year)} becomes the current year. Its {classes} "
            f"class{'es' if classes != 1 else ''} (grade, section, teacher) are "
            "copied from this year with no students; you will enrol students again."
        ),
        html.Li(
            "A principal can undo this with Reopen Academic Year, as long as "
            f"{next_school_year(year)} has no enrolled students."
        ),
    ]

    warnings = []
    periods = get_quarter_periods(year)
    unset = [q for q in QUARTERS if None in periods[q]]
    if unset:
        warnings.append(f"Quarter dates are not set for: {', '.join(unset)}.")
    last_end = periods[QUARTERS[-1]][1]
    if last_end and datetime.date.today() < last_end:
        warnings.append(
            f"{QUARTERS[-1]} ends on {fmt_date(last_end)}. Ending the year now closes it early."
        )
    if students:
        warnings.append(
            f"{students} active enrolment{'s' if students != 1 else ''} in {classes} "
            f"class{'es' if classes != 1 else ''} will be left as they are."
        )

    body = [html.P(f"You are about to end academic year {year}:"), html.Ul(items)]
    if warnings:
        body.append(
            dbc.Alert(
                [
                    html.Strong("Check before continuing"),
                    html.Ul([html.Li(w) for w in warnings], className="mb-0"),
                ],
                color="warning",
                className="mb-0",
            )
        )
    return body


@app.callback(
    [
        Output("end_year_modal", "is_open"),
        Output("end_year_body", "children"),
        Output("end_year_prompt", "children"),
        Output("end_year_confirm_text", "value"),
        Output("end_year_expected", "data"),
        Output("class_year_refresh", "data"),
        Output("class_page_alert", "children"),
        Output("class_page_alert", "color"),
        Output("class_page_alert", "is_open"),
    ],
    [
        Input("end_year_btn", "n_clicks"),
        Input("end_year_cancel_btn", "n_clicks"),
        Input("end_year_confirm_btn", "n_clicks"),
    ],
    [
        State("class_year_refresh", "data"),
        State("currentuserid", "data"),
        State("end_year_confirm_text", "value"),
        State("end_year_expected", "data"),
    ],
    prevent_initial_call=True,
)
def end_academic_year(
    end_clicks, cancel_clicks, confirm_clicks, refresh_value, userid, typed, expected
):
    trigger_id = get_triggered_component()
    triggered = callback_context.triggered

    if trigger_id is None or not triggered or not triggered[0].get("value"):
        raise PreventUpdate

    skip = [no_update] * 4  # body, prompt, text, expected

    if trigger_id == "end_year_cancel_btn":
        return False, *skip, no_update, no_update, no_update, no_update

    # Checked again on the server: a disabled button alone is not a safeguard.
    if not is_principal(userid):
        return (
            False, *skip, no_update,
            "Only the principal can end an academic year.", "danger", True,
        )

    current = get_current_school_year()

    if trigger_id == "end_year_btn":
        return (
            True,
            end_year_summary(current),
            f"Type {current} to confirm",
            "",
            current,
            no_update, no_update, no_update, no_update,
        )

    if trigger_id == "end_year_confirm_btn":
        if (typed or "").strip() != current or expected != current:
            raise PreventUpdate
        try:
            ended, new_year = end_current_school_year()
        except Exception as exc:
            return (
                False, *skip, no_update,
                f"Unable to end the academic year: {exc}", "danger", True,
            )
        return (
            False, *skip,
            (refresh_value or 0) + 1,
            f"Academic year {ended} has ended. {new_year} is now the current "
            "academic year, with last year's classes copied over (no students yet).",
            "success",
            True,
        )

    raise PreventUpdate


@app.callback(
    Output("end_year_confirm_btn", "disabled"),
    Input("end_year_confirm_text", "value"),
    State("end_year_expected", "data"),
)
def enable_end_year_confirm(typed, expected):
    return not expected or (typed or "").strip() != expected


# =============================================================================
# CALLBACK: REOPEN ACADEMIC YEAR (principal only; undoes "End Academic Year")
# =============================================================================

@app.callback(
    [
        Output("reopen_year_confirm", "displayed"),
        Output("class_year_refresh", "data", allow_duplicate=True),
        Output("class_page_alert", "children", allow_duplicate=True),
        Output("class_page_alert", "color", allow_duplicate=True),
        Output("class_page_alert", "is_open", allow_duplicate=True),
    ],
    [
        Input("reopen_year_btn", "n_clicks"),
        Input("reopen_year_confirm", "submit_n_clicks"),
    ],
    [
        State("class_year_refresh", "data"),
        State("currentuserid", "data"),
    ],
    prevent_initial_call=True,
)
def reopen_academic_year(open_clicks, confirm_clicks, refresh_value, userid):
    trigger_id = get_triggered_component()
    triggered = callback_context.triggered

    if trigger_id is None or not triggered or not triggered[0].get("value"):
        raise PreventUpdate

    # Checked again on the server: a disabled button alone is not a safeguard.
    if not is_principal(userid):
        return (
            False, no_update,
            "Only the principal can reopen an academic year.", "danger", True,
        )

    if trigger_id == "reopen_year_btn":
        return True, no_update, no_update, no_update, no_update

    if trigger_id == "reopen_year_confirm":
        try:
            reopened, removed = reopen_last_school_year()
        except ValueError as exc:
            return False, no_update, str(exc), "warning", True
        except Exception as exc:
            return (
                False, no_update,
                f"Unable to reopen the academic year: {exc}", "danger", True,
            )
        return (
            False,
            (refresh_value or 0) + 1,
            f"Academic year {reopened} has been reopened and is the current year "
            f"again. {removed} and its classes were removed.",
            "success",
            True,
        )

    raise PreventUpdate


# =============================================================================
# CALLBACK: CREATE / EDIT CLASSES AND DISPLAY THE CLASS LIST
# Classes belong to an academic year. They have no quarter.
# =============================================================================

@app.callback(
    [
        Output("class_modal", "is_open"),
        Output("class_teacher_dropdown", "options"),
        Output("class_alert", "children"),
        Output("class_alert", "color"),
        Output("class_alert", "is_open"),
        Output("class_list_container", "children"),
        Output("class_grade_level", "value"),
        Output("class_section", "value"),
        Output("class_school_year", "value"),
        Output("class_teacher_dropdown", "value"),
        Output("class_teacher_dropdown", "disabled"),
        Output("class_modal_title", "children"),
        Output("editing_class_id", "data"),
    ],
    [
        Input("url", "pathname"),
        Input("add_class_btn", "n_clicks"),
        Input("class_modal_cancel_btn", "n_clicks"),
        Input("class_modal_save_btn", "n_clicks"),
        Input("class_year_filter", "value"),
        Input("class_profile_refresh_store", "data"),
        Input({"type": "edit_class", "index": ALL}, "n_clicks"),
    ],
    [
        State("class_modal", "is_open"),
        State("class_grade_level", "value"),
        State("class_section", "value"),
        State("class_teacher_dropdown", "value"),
        State("editing_class_id", "data"),
        State("currentuserid", "data"),
    ],
)
def manage_class_profiles(
    pathname,
    add_clicks,
    cancel_clicks,
    save_clicks,
    year_filter,
    refresh_value,
    edit_clicks,
    is_open,
    grade,
    section,
    teacher_id,
    editing_class_id,
    userid,
):
    if not pathname or pathname.rstrip("/") != PAGE_PATH.rstrip("/"):
        raise PreventUpdate

    trigger_id = get_triggered_component()
    user = access.get_user(userid)
    is_principal_user = user is not None and user.get("designation") == "principal"
    employee_scope = access.scope_employee_id(user)
    triggered = callback_context.triggered
    triggered_value = triggered[0].get("value") if triggered else None

    current_year = get_current_school_year()
    selected_year = year_filter or current_year
    year_is_open = not is_year_ended(selected_year)

    modal_open = bool(is_open)
    teacher_options = no_update

    alert_text = ""
    alert_color = "success"
    alert_open = False

    grade_output = grade
    section_output = section
    school_year_output = current_year
    teacher_output = teacher_id
    teacher_dropdown_disabled = False

    modal_title = "Create a Class"
    editing_id_output = editing_class_id

    is_teacher_user = user is not None and user.get("designation") == "teacher"
    is_class_mutation = (
        trigger_id in ("add_class_btn", "class_modal_save_btn")
        or (isinstance(trigger_id, dict) and trigger_id.get("type") == "edit_class")
    )
    if is_class_mutation and not access.can_add_class(user):
        alert_text = "Only the Principal or an assigned Teacher can create or edit classes."
        alert_color = "warning"
        alert_open = True
        modal_open = False
        editing_id_output = None

    # ADD CLASS
    elif trigger_id == "add_class_btn":
        modal_open = True
        teacher_options = get_teacher_options()
        grade_output = None
        section_output = None
        teacher_output = user["employeeid"] if is_teacher_user else None
        teacher_dropdown_disabled = is_teacher_user
        modal_title = "Create a Class"
        editing_id_output = None

    # EDIT CLASS
    elif (
        isinstance(trigger_id, dict)
        and trigger_id.get("type") == "edit_class"
        and triggered_value
    ):
        class_id_to_edit = int(trigger_id["index"])

        if not access.can_edit_class(user, class_id_to_edit):
            df_edit = None
        else:
            df_edit = db.getDataFromDB(
                """
                SELECT grade_level, student_section, school_year, employee_id
                FROM student_class
                WHERE class_id = %s
                  AND COALESCE(class_delete_ind, FALSE) = FALSE
                  AND (%s IS NULL OR employee_id = %s)
                """,
                [class_id_to_edit, user["employeeid"] if is_teacher_user else employee_scope,
                 user["employeeid"] if is_teacher_user else employee_scope],
                ["grade_level", "student_section", "school_year", "employee_id"],
            )

        if df_edit is None or df_edit.empty:
            alert_text = "This class could not be found."
            alert_color = "warning"
            alert_open = True
            modal_open = False
            editing_id_output = None

        elif is_year_ended(str(df_edit.iloc[0]["school_year"])):
            alert_text = (
                "This class belongs to an ended academic year "
                "and can no longer be edited."
            )
            alert_color = "warning"
            alert_open = True
            modal_open = False
            editing_id_output = None

        else:
            edit_row = df_edit.iloc[0]
            school_year_output = str(edit_row["school_year"])
            grade_output = int(edit_row["grade_level"])
            section_output = edit_row["student_section"]
            teacher_output = (
                int(edit_row["employee_id"])
                if pd.notna(edit_row["employee_id"])
                else None
            )
            editing_id_output = class_id_to_edit
            modal_title = "Edit Class"
            modal_open = True
            teacher_options = get_teacher_options()
            teacher_dropdown_disabled = is_teacher_user
            if is_teacher_user:
                teacher_output = user["employeeid"]

    # CANCEL
    elif trigger_id == "class_modal_cancel_btn":
        modal_open = False
        editing_id_output = None

    # SAVE CLASS
    elif trigger_id == "class_modal_save_btn":

        if not all(
            value is not None and str(value).strip()
            for value in [grade, section]
        ):
            alert_text = "Please complete Grade Level and Section."
            alert_color = "warning"
            alert_open = True
            modal_open = True

        else:
            try:
                grade_value = int(grade)

                if grade_value < 1 or grade_value > 6:
                    raise ValueError("Grade Level must be between 1 and 6.")

                section_value = section.strip()

                # A section name can only be used once per academic year.
                # (It is reused every year, so it is NOT unique across years.)
                target_year = current_year
                if is_year_ended(target_year):
                    raise PermissionError("The current academic year is closed to class changes.")
                if editing_class_id is not None:
                    df_year = db.getDataFromDB(
                        "SELECT school_year FROM student_class WHERE class_id = %s",
                        [editing_class_id], ["school_year"]
                    )
                    if df_year is None or df_year.empty:
                        raise ValueError("The selected class no longer exists.")
                    target_year = str(df_year.iloc[0]["school_year"])
                    if is_year_ended(target_year):
                        raise PermissionError("Classes in an ended academic year are read-only.")

                df_existing = db.getDataFromDB(
                    """
                    SELECT class_id
                    FROM student_class
                    WHERE LOWER(BTRIM(student_section)) = LOWER(BTRIM(%s))
                      AND school_year = %s
                      AND COALESCE(class_delete_ind, FALSE) = FALSE
                      AND (%s IS NULL OR class_id <> %s)
                    LIMIT 1
                    """,
                    [
                        section_value,
                        target_year,
                        editing_class_id,
                        editing_class_id,
                    ],
                    ["class_id"],
                )

                if df_existing is not None and not df_existing.empty:
                    alert_text = (
                        "This section name is already used in this academic "
                        "year. Section names must be unique within a year."
                    )
                    alert_color = "warning"
                    alert_open = True
                    modal_open = True

                elif editing_class_id is not None:
                    if not access.can_edit_class(user, editing_class_id):
                        raise PermissionError("You can edit only your own assigned classes.")
                    assigned_teacher_id = user["employeeid"] if is_teacher_user else teacher_id
                    if is_teacher_user:
                        db.modifyDB(
                            """
                            UPDATE student_class
                            SET grade_level = %s, student_section = %s
                            WHERE class_id = %s AND employee_id = %s
                              AND COALESCE(class_delete_ind, FALSE) = FALSE
                              AND COALESCE(class_archive_ind, FALSE) = FALSE
                            """,
                            [grade_value, section_value, editing_class_id, user["employeeid"]],
                        )
                    else:
                        db.modifyDB(
                            """
                            UPDATE student_class
                            SET grade_level = %s, student_section = %s, employee_id = %s
                            WHERE class_id = %s AND COALESCE(class_delete_ind, FALSE) = FALSE
                            """,
                            [grade_value, section_value, assigned_teacher_id, editing_class_id],
                        )
                    alert_text = "Class updated successfully."
                    alert_open = True
                    modal_open = False
                    editing_id_output = None

                else:
                    # New classes always go into the current academic year.
                    db.modifyDB(
                        """
                        INSERT INTO student_class
                            (grade_level, student_section, school_year, employee_id)
                        VALUES (%s, %s, %s, %s)
                        """,
                        [grade_value, section_value, current_year,
                         user["employeeid"] if is_teacher_user else teacher_id],
                    )
                    alert_text = "Class created successfully."
                    alert_open = True
                    modal_open = False

            except Exception as exc:
                alert_text = f"Unable to save class: {exc}"
                alert_color = "danger"
                alert_open = True
                modal_open = True

    # DISPLAY CLASS LIST (selected academic year)
    df_classes = db.getDataFromDB(
        """
        SELECT
            sc.class_id,
            sc.grade_level,
            sc.student_section,
            t.teacher_name,
            COUNT(pe.enrolment_id) AS student_count
        FROM student_class sc
        LEFT JOIN teacher t
            ON sc.employee_id = t.employee_id
        LEFT JOIN program_enrolment pe
            ON sc.class_id = pe.class_id
           AND COALESCE(pe.enrolment_status, TRUE) = TRUE
        WHERE COALESCE(sc.class_delete_ind, FALSE) = FALSE
          AND sc.school_year = %s
          AND (%s IS NULL OR sc.employee_id = %s)
        GROUP BY sc.class_id, sc.grade_level, sc.student_section, t.teacher_name
        ORDER BY sc.grade_level, LOWER(sc.student_section)
        """,
        [selected_year, employee_scope, employee_scope],
        ["class_id", "grade_level", "student_section", "teacher_name", "student_count"],
    )

    if df_classes is None or df_classes.empty:
        empty_message = (
            "No classes were recorded for this academic year."
            if not year_is_open
            else (
                "No classes are assigned to you for this academic year."
                if not is_principal_user
                else "No classes yet for this academic year. Click 'Add a Class' to get started."
            )
        )
        class_content = dbc.Alert(empty_message, color="info", className="m-0")

    else:
        header = html.Thead(
            html.Tr(
                [
                    html.Th("Grade"),
                    html.Th("Section"),
                    html.Th("Teacher"),
                    html.Th("Enrolled", className="text-center"),
                    html.Th("Actions", className="text-end"),
                ]
            )
        )

        body_rows = []
        for _, row in df_classes.iterrows():
            class_id = int(row["class_id"])

            actions = [
                dbc.Button(
                    "View Students",
                    href=f"/student-details/{class_id}",
                    color="primary",
                    outline=True,
                    size="sm",
                    className="me-2",
                )
            ]

            can_edit_this_class = access.can_edit_class(user, class_id)
            if year_is_open and can_edit_this_class:
                actions.append(
                    dbc.Button(
                        "Edit",
                        id={"type": "edit_class", "index": class_id},
                        color="info",
                        outline=True,
                        size="sm",
                        className="me-2",
                        n_clicks=0,
                    )
                )
            if year_is_open and is_principal_user:
                actions.append(
                    dbc.Button(
                        "Delete",
                        id={"type": "delete_class", "index": class_id},
                        color="danger",
                        outline=True,
                        size="sm",
                        n_clicks=0,
                    )
                )

            body_rows.append(
                html.Tr(
                    [
                        html.Td(f"Grade {int(row['grade_level'])}"),
                        html.Td(row["student_section"], className="fw-semibold"),
                        html.Td(row["teacher_name"] or "No teacher assigned"),
                        html.Td(int(row["student_count"] or 0), className="text-center"),
                        html.Td(actions, className="text-end text-nowrap"),
                    ]
                )
            )

        class_content = dbc.Table(
            [header, html.Tbody(body_rows)],
            hover=True,
            striped=True,
            responsive=True,
            className="align-middle mb-0",
        )

    return (
        modal_open,
        teacher_options,
        alert_text,
        alert_color,
        alert_open,
        class_content,
        grade_output,
        section_output,
        school_year_output,
        teacher_output,
        teacher_dropdown_disabled,
        modal_title,
        editing_id_output,
    )


# =============================================================================
# CALLBACK: QUARTER DATES (manual start / end date for each quarter)
# =============================================================================

QD_START = [f"qd_start_{i}" for i in range(1, len(QUARTERS) + 1)]
QD_END = [f"qd_end_{i}" for i in range(1, len(QUARTERS) + 1)]


def _iso_or_none(day):
    return day.isoformat() if day else None


def _parse_date(value):
    if not value:
        return None
    return datetime.date.fromisoformat(str(value)[:10])


@app.callback(
    [
        Output("qd_modal", "is_open"),
        Output("qd_title", "children"),
        *[Output(i, "value") for i in QD_START],
        *[Output(i, "value") for i in QD_END],
        Output("qd_alert", "children"),
        Output("qd_alert", "color"),
        Output("qd_alert", "is_open"),
        # The modal closes on a successful save, so the confirmation goes to the page alert.
        Output("class_page_alert", "children", allow_duplicate=True),
        Output("class_page_alert", "color", allow_duplicate=True),
        Output("class_page_alert", "is_open", allow_duplicate=True),
    ],
    [
        Input("qd_open_btn", "n_clicks"),
        Input("qd_cancel_btn", "n_clicks"),
        Input("qd_save_btn", "n_clicks"),
    ],
    [
        State("class_year_filter", "value"),
        *[State(i, "value") for i in QD_START],
        *[State(i, "value") for i in QD_END],
        State("currentuserid", "data"),
    ],
    prevent_initial_call=True,
)
def manage_quarter_dates(open_clicks, cancel_clicks, save_clicks, year, *callback_values):
    userid = callback_values[-1]
    date_values = callback_values[:-1]
    trigger_id = get_triggered_component()
    triggered = callback_context.triggered
    if not triggered or not triggered[0].get("value"):
        raise PreventUpdate

    user = access.get_user(userid)
    if user is None or user.get("designation") == "teacher":
        return (False, no_update, *([no_update] * (2 * len(QUARTERS))),
                "Teachers are not permitted to change quarter dates.",
                "danger", True, no_update, no_update, no_update)

    year = year or get_current_school_year()
    title = f"Quarter Dates: {year}"
    keep = [no_update] * (2 * len(QUARTERS))
    page = (no_update, no_update, no_update)

    if trigger_id == "qd_cancel_btn":
        return (False, no_update, *keep, "", "success", False, *page)

    if trigger_id == "qd_open_btn":
        ensure_quarter_cycles(year)
        periods = get_quarter_periods(year)
        starts = [_iso_or_none(periods[q][0]) for q in QUARTERS]
        ends = [_iso_or_none(periods[q][1]) for q in QUARTERS]
        if is_year_ended(year):
            return (True, title, *starts, *ends,
                    "This academic year has ended. Its quarter dates are view-only.",
                    "info", True, *page)
        return (True, title, *starts, *ends, "", "success", False, *page)

    if trigger_id == "qd_save_btn":
        if is_year_ended(year):
            return (True, no_update, *keep,
                    "This academic year has ended. Its quarter dates can no longer be changed.",
                    "warning", True, *page)
        n = len(QUARTERS)
        try:
            starts = [_parse_date(v) for v in date_values[:n]]
            ends = [_parse_date(v) for v in date_values[n:]]
        except ValueError:
            return (True, no_update, *keep, "One of the dates is not valid.", "warning", True, *page)

        periods = {q: (starts[i], ends[i]) for i, q in enumerate(QUARTERS)}
        error = save_quarter_periods(year, periods)
        if error:
            return (True, no_update, *keep, error, "warning", True, *page)
        # Success: close the modal and confirm on the page.
        return (False, no_update, *keep, "", "success", False,
                f"Quarter dates for {year} saved.", "success", True)

    raise PreventUpdate


# =============================================================================
# CALLBACK: SOFT-DELETE CLASSES
# (Per-class archive/restore was removed; ending the academic year replaces it.)
# =============================================================================

@app.callback(
    [
        Output("confirm_delete_class", "displayed"),
        Output("pending_delete_class_id", "data"),
        Output("class_profile_refresh_store", "data"),
    ],
    [
        Input(
            {"type": "delete_class", "index": ALL},
            "n_clicks",
        ),
        Input("confirm_delete_class", "submit_n_clicks"),
    ],
    [
        State("pending_delete_class_id", "data"),
        State("class_profile_refresh_store", "data"),
        State("currentuserid", "data"),
    ],
    prevent_initial_call=True,
)
def manage_class_status(
    delete_clicks,
    confirm_clicks,
    pending_delete_id,
    refresh_value,
    userid,
):
    user = access.get_user(userid)
    if user is None or user.get("designation") != "principal":
        raise PreventUpdate

    trigger_id = get_triggered_component()

    if trigger_id is None:
        raise PreventUpdate

    triggered = callback_context.triggered

    # Ignore buttons that were just rendered with n_clicks = 0.
    if not triggered or not triggered[0].get("value"):
        raise PreventUpdate

    refresh_value = (refresh_value or 0) + 1

    if trigger_id == "confirm_delete_class":
        if pending_delete_id is None:
            raise PreventUpdate

        db.modifyDB(
            """
            UPDATE student_class
            SET class_delete_ind = TRUE
            WHERE class_id = %s
            """,
            [int(pending_delete_id)],
        )

        return False, None, refresh_value

    if (
        isinstance(trigger_id, dict)
        and trigger_id.get("type") == "delete_class"
    ):
        return (
            True,
            int(trigger_id["index"]),
            refresh_value - 1,
        )

    raise PreventUpdate