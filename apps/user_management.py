import secrets
from datetime import date, datetime

import dash_bootstrap_components as dbc
import psycopg2.errors
from dash import ALL, dcc, html, callback_context, no_update
from dash.dependencies import Input, Output, State
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db
from apps import access


PAGE_PATH = "/user_management"
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

NAME_MAX = 70
ADDRESS_MAX = 255
CONTACT_MIN_DIGITS = 7
CONTACT_MAX_DIGITS = 15

DESIGNATION_OPTIONS = [
    {"label": label, "value": key}
    for key, label in access.DESIGNATIONS.items()
]


def make_code():
    return "".join(secrets.choice(CODE_CHARS) for _ in range(6))


def clean_text(value):
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def combined_name(first, middle, last):
    first = clean_text(first)
    middle = clean_text(middle)
    last = clean_text(last)
    given = " ".join(part for part in (first, middle) if part)
    if last and given:
        return f"{last}, {given}"
    return last or given or "-"


def date_input_value(value):
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    value = clean_text(value)
    return value[:10] if value else ""


def is_principal(userid):
    user = access.get_user(userid)
    return user is not None and user.get("designation") == "principal"


def valid_name_text(value):
    return all(ch.isalpha() or ch in " .'-" for ch in value)


def message_body(messages):
    """Inline message content: one message as a sentence, several as a list."""
    if len(messages) == 1:
        return messages[0]
    return html.Ul([html.Li(message) for message in messages], className="mb-0")


def validate_employee(first, middle, last, designation, contact, birthdate, address, status=None):
    """Return (errors, cleaned). Cleaned values are only used when errors is empty."""
    errors = []

    first_c = clean_text(first)
    middle_c = clean_text(middle)
    last_c = clean_text(last)

    if not first_c:
        errors.append("First name is required.")
    if not last_c:
        errors.append("Last name is required.")

    for label, value in (("First name", first_c), ("Middle name", middle_c), ("Last name", last_c)):
        if value and len(value) > NAME_MAX:
            errors.append(f"{label} must be {NAME_MAX} characters or fewer.")
        if value and not valid_name_text(value):
            errors.append(
                f"{label} may only contain letters, spaces, periods, apostrophes, and hyphens."
            )

    full_name = combined_name(first_c, middle_c, last_c)
    if first_c and last_c and len(full_name) > NAME_MAX:
        errors.append(f"The full name must be {NAME_MAX} characters or fewer.")

    if not designation or designation not in access.DESIGNATIONS:
        errors.append("Please select a valid designation.")

    contact_c = clean_text(contact)
    contact_digits = contact_c.replace(" ", "").replace("-", "")
    if contact_c and (
        not contact_digits.isdigit()
        or not CONTACT_MIN_DIGITS <= len(contact_digits) <= CONTACT_MAX_DIGITS
    ):
        errors.append(
            "Contact number must contain only digits (spaces and hyphens are allowed) "
            f"and be {CONTACT_MIN_DIGITS} to {CONTACT_MAX_DIGITS} digits long."
        )

    birth_c = clean_text(birthdate)
    birth_iso = None
    if birth_c:
        try:
            birth_value = date.fromisoformat(birth_c)
        except ValueError:
            errors.append("Birthday must be a valid date.")
        else:
            if birth_value > date.today():
                errors.append("Birthday cannot be in the future.")
            elif birth_value.year < 1900:
                errors.append("Birthday must be after 1900.")
            else:
                birth_iso = birth_value.isoformat()

    address_c = clean_text(address)
    if len(address_c) > ADDRESS_MAX:
        errors.append(f"Address must be {ADDRESS_MAX} characters or fewer.")

    if status is not None and status not in ("0", "1"):
        errors.append("Employment status must be Active or Inactive.")

    cleaned = {
        "first": first_c,
        "middle": middle_c or None,
        "last": last_c,
        "full_name": full_name,
        "designation": designation,
        "contact": contact_digits or None,
        "birthdate": birth_iso,
        "address": address_c or None,
    }
    return errors, cleaned


def name_taken(full_name, exclude_employee_id=None):
    """True if another roster row already uses this name (case-insensitive)."""
    if exclude_employee_id is None:
        df = db.getDataFromDB(
            "SELECT employee_id FROM teacher WHERE LOWER(BTRIM(teacher_name)) = LOWER(%s)",
            [full_name], ["employee_id"]
        )
    else:
        df = db.getDataFromDB(
            """
            SELECT employee_id FROM teacher
            WHERE LOWER(BTRIM(teacher_name)) = LOWER(%s)
              AND employee_id <> %s
            """,
            [full_name, exclude_employee_id], ["employee_id"]
        )
    return df is not None and not df.empty


def get_employee(employee_id):
    sql = """
        SELECT
            employee_id,
            teacher_first_name AS first_name,
            teacher_middle_name AS middle_name,
            teacher_last_name AS last_name,
            teacher_name AS name,
            designation,
            contact_number AS contact,
            birthdate,
            address,
            COALESCE(employee_active, TRUE) AS active,
            signup_code AS code
        FROM teacher
        WHERE employee_id = %s
    """
    df = db.getDataFromDB(
        sql, [employee_id],
        ["employee_id", "first_name", "middle_name", "last_name", "name",
         "designation", "contact", "birthdate", "address", "active", "code"]
    )
    if df is None or df.empty:
        return None
    return df.iloc[0].to_dict()


def get_roster():
    sql = """
        SELECT
            t.employee_id,
            t.teacher_first_name AS first_name,
            t.teacher_middle_name AS middle_name,
            t.teacher_last_name AS last_name,
            t.teacher_name AS name,
            t.designation,
            t.contact_number AS contact,
            t.birthdate,
            t.address,
            COALESCE(t.employee_active, TRUE) AS active,
            t.signup_code AS code,
            EXISTS (
                SELECT 1 FROM users u
                WHERE u.employee_id = t.employee_id
                  AND COALESCE(u.user_delete_ind, FALSE) = FALSE
            ) AS registered,
            (
                SELECT COUNT(*) FROM student_class sc
                WHERE sc.employee_id = t.employee_id
                  AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
                  AND COALESCE(sc.class_archive_ind, FALSE) = FALSE
            ) AS class_count
        FROM teacher t
        ORDER BY COALESCE(t.employee_active, TRUE) DESC,
                 t.teacher_last_name, t.teacher_first_name
    """
    return db.getDataFromDB(
        sql, None,
        ["employee_id", "first_name", "middle_name", "last_name", "name",
         "designation", "contact", "birthdate", "address", "active", "code",
         "registered", "class_count"]
    )


# =============================================================================
# PAGE LAYOUT
# =============================================================================

layout = html.Div([
    dcc.Store(id="er_refresh", data=0),
    dcc.Store(id="er_selected_employee", data=None),

    html.H2("Employee Roster", className="fw-bold text-primary"),
    html.P(
        "Manage employee information, registration, and employment status.",
        className="text-muted"
    ),

    dbc.Alert(id="er_alert", is_open=False, dismissable=True, duration=5000),

    dbc.Row([
        dbc.Col([
            dbc.Label("Search Employee"),
            dbc.Input(id="er_filter_name", placeholder="Search by employee name...")
        ], md=5),
        dbc.Col([
            dbc.Label("Designation"),
            dbc.Select(
                id="er_filter_designation",
                options=[{"label": "All Designations", "value": "all"}] + DESIGNATION_OPTIONS,
                value="all"
            )
        ], md=3),
        dbc.Col([
            dbc.Label("Employment Status"),
            dbc.Select(
                id="er_filter_status",
                options=[
                    {"label": "Active Employees", "value": "active"},
                    {"label": "Inactive Employees", "value": "inactive"},
                    {"label": "All Employees", "value": "all"}
                ],
                value="active"
            )
        ], md=4)
    ], className="g-3 mb-4"),

    dbc.Card([
        dbc.CardHeader(
            dbc.Row([
                dbc.Col(
                    html.H5("Employee List", className="m-0 fw-bold"),
                    width="auto", className="align-self-center"
                ),
                dbc.Col(
                    dbc.Button(
                        "+ Add Employee", id="er_add_open", color="primary",
                        size="sm", n_clicks=0, className="ms-auto"
                    ),
                    width="auto", className="ms-auto"
                )
            ], className="align-items-center g-2")
        ),
        dbc.CardBody(html.Div(id="er_table"))
    ], className="shadow-sm border-0"),

    # Add Employee modal
    dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Add Employee")),
        dbc.ModalBody([
            dbc.Alert(id="er_add_modal_alert", is_open=False, dismissable=True),
            dbc.Row([
                dbc.Col([dbc.Label("First Name"), dbc.Input(id="er_new_first")], md=4),
                dbc.Col([dbc.Label("Middle Name"), dbc.Input(id="er_new_middle")], md=4),
                dbc.Col([dbc.Label("Last Name"), dbc.Input(id="er_new_last")], md=4)
            ], className="g-2 mb-3"),
            dbc.Label("Designation"),
            dbc.Select(id="er_new_designation", options=DESIGNATION_OPTIONS,
                       value="teacher", className="mb-3"),
            dbc.Label("Contact Number"),
            dbc.Input(id="er_new_contact", className="mb-3"),
            dbc.Label("Birthday"),
            dbc.Input(id="er_new_birthdate", type="date", className="mb-3"),
            dbc.Label("Address"),
            dbc.Textarea(id="er_new_address", rows=3)
        ]),
        dbc.ModalFooter([
            dbc.Button("Cancel", id="er_add_cancel", color="secondary", outline=True),
            dbc.Button("Add Employee", id="er_add", color="primary")
        ])
    ], id="er_add_modal", is_open=False, centered=True),

    # Edit Employee modal
    dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Edit Employee Information")),
        dbc.ModalBody([
            dbc.Alert(id="er_edit_alert", is_open=False, dismissable=True),
            dbc.Row([
                dbc.Col([dbc.Label("First Name"), dbc.Input(id="er_edit_first")], md=4),
                dbc.Col([dbc.Label("Middle Name"), dbc.Input(id="er_edit_middle")], md=4),
                dbc.Col([dbc.Label("Last Name"), dbc.Input(id="er_edit_last")], md=4)
            ], className="g-2 mb-3"),
            dbc.Label("Designation"),
            dbc.Select(id="er_edit_designation", options=DESIGNATION_OPTIONS, className="mb-3"),
            dbc.Label("Contact Number"),
            dbc.Input(id="er_edit_contact", className="mb-3"),
            dbc.Label("Birthday"),
            dbc.Input(id="er_edit_birthdate", type="date", className="mb-3"),
            dbc.Label("Address"),
            dbc.Textarea(id="er_edit_address", rows=3, className="mb-3"),
            html.Hr(),
            dbc.Label("Employment Status"),
            dbc.RadioItems(
                id="er_edit_status", inline=True,
                options=[{"label": "Active", "value": "1"},
                         {"label": "Inactive", "value": "0"}]
            ),
            html.Small(
                "Inactive employees are hidden from the default roster view. Their historical records are retained.",
                className="text-muted d-block mt-2"
            )
        ]),
        dbc.ModalFooter([
            dbc.Button("Cancel", id="er_edit_cancel", color="secondary", outline=True),
            dbc.Button("Save Changes", id="er_edit_save", color="primary")
        ])
    ], id="er_edit_modal", is_open=False, centered=True, backdrop="static"),
])


# =============================================================================
# RENDER TABLE AND APPLY FILTERS
# =============================================================================

@app.callback(
    Output("er_table", "children"),
    [
        Input("url", "pathname"),
        Input("er_refresh", "data"),
        Input("er_filter_name", "value"),
        Input("er_filter_designation", "value"),
        Input("er_filter_status", "value")
    ],
    State("currentuserid", "data")
)
def render_roster(pathname, refresh, search_name, filter_designation, filter_status, userid):
    user = access.get_user(userid)
    if pathname != PAGE_PATH or not access.can_view_employee_roster(user):
        raise PreventUpdate
    principal = access.can_manage_employees(user)

    df = get_roster()
    if df is None or df.empty:
        return dbc.Alert("No employees have been added yet.", color="info")

    if search_name and search_name.strip():
        search = search_name.strip().lower()
        def matches_name(row):
            name = combined_name(row["first_name"], row["middle_name"], row["last_name"])
            if name == "-":
                name = clean_text(row["name"])
            return search in name.lower()
        df = df[df.apply(matches_name, axis=1)]

    if filter_designation and filter_designation != "all":
        df = df[df["designation"] == filter_designation]

    if filter_status == "active":
        df = df[df["active"] == True]
    elif filter_status == "inactive":
        df = df[df["active"] == False]

    if df.empty:
        return dbc.Alert("No employees match the selected filters.", color="info")

    rows = []
    for _, row in df.iterrows():
        employee_id = int(row["employee_id"])
        name = combined_name(row["first_name"], row["middle_name"], row["last_name"])
        if name == "-":
            name = clean_text(row["name"]) or "Unnamed Employee"

        designation = access.DESIGNATIONS.get(row["designation"], "-")
        status_badge = (
            dbc.Badge("Active", color="success") if bool(row["active"])
            else dbc.Badge("Inactive", color="secondary")
        )

        if bool(row["registered"]):
            account = dbc.Badge("Registered", color="info")
        elif principal and clean_text(row["code"]) and bool(row["active"]):
            account = html.Span([
                "Registration Code: ",
                html.Code(clean_text(row["code"]), className="fw-bold")
            ])
        else:
            # Registration codes are credentials; never expose them to read-only roles.
            account = dbc.Badge("Not Registered", color="warning") if bool(row["active"]) else "-"

        birthday = "-"
        if row["birthdate"] is not None:
            birthday = date_input_value(row["birthdate"])
            if birthday:
                try:
                    birthday = datetime.strptime(birthday, "%Y-%m-%d").strftime("%b %d, %Y")
                except ValueError:
                    pass
            else:
                birthday = "-"

        # Only teachers are assigned classes; other designations are N/A.
        if row["designation"] == "teacher":
            classes = int(row["class_count"] or 0)
        else:
            classes = "N/A"

        rows.append(html.Tr([
            html.Td(name),
            html.Td(designation),
            html.Td(clean_text(row["contact"]) or "-"),
            html.Td(birthday),
            html.Td(status_badge),
            html.Td(account),
            html.Td(classes),
            html.Td(
                dbc.Button(
                    "Edit", id={"type": "er_edit_button", "index": employee_id},
                    color="primary", outline=True, size="sm", n_clicks=0
                ) if principal else "View only"
            )
        ]))

    return dbc.Table([
        html.Thead(html.Tr([
            html.Th("Employee Name"), html.Th("Designation"),
            html.Th("Contact Number"), html.Th("Birthday"),
            html.Th("Status"), html.Th("Account Status"),
            html.Th("Active Classes"), html.Th("Actions" if principal else "Access")
        ])),
        html.Tbody(rows)
    ], bordered=True, hover=True, responsive=True, striped=True, className="align-middle")


@app.callback(
    Output("er_add_open", "style"),
    Input("url", "pathname"),
    State("currentuserid", "data"),
)
def employee_add_button_visibility(pathname, userid):
    user = access.get_user(userid)
    if pathname != PAGE_PATH or not access.can_manage_employees(user):
        return {"display": "none"}
    return {}


# =============================================================================
# ADD EMPLOYEE MODAL AND INSERT
# =============================================================================

@app.callback(
    [
        Output("er_add_modal", "is_open"),
        Output("er_add_modal_alert", "children"),
        Output("er_add_modal_alert", "color"),
        Output("er_add_modal_alert", "is_open"),
        Output("er_refresh", "data"),
        Output("er_new_first", "value"),
        Output("er_new_middle", "value"),
        Output("er_new_last", "value"),
        Output("er_new_contact", "value"),
        Output("er_new_birthdate", "value"),
        Output("er_new_address", "value"),
        Output("er_alert", "children"),
        Output("er_alert", "color"),
        Output("er_alert", "is_open"),
    ],
    [Input("er_add_open", "n_clicks"), Input("er_add_cancel", "n_clicks"), Input("er_add", "n_clicks")],
    [
        State("er_add_modal", "is_open"), State("currentuserid", "data"),
        State("er_refresh", "data"), State("er_new_first", "value"),
        State("er_new_middle", "value"), State("er_new_last", "value"),
        State("er_new_designation", "value"), State("er_new_contact", "value"),
        State("er_new_birthdate", "value"), State("er_new_address", "value")
    ],
    prevent_initial_call=True
)
def manage_add_employee(open_clicks, cancel_clicks, add_clicks, is_open, userid, refresh,
                        first, middle, last, designation, contact, birthdate, address):
    trigger = callback_context.triggered_id
    if not is_principal(userid):
        raise PreventUpdate

    if trigger == "er_add_open":
        # Open the modal with a clear message area.
        return (True, "", "danger", False, *([no_update] * 10))

    if trigger == "er_add_cancel":
        return (False, "", "danger", False, no_update,
                "", "", "", "", None, "",
                no_update, no_update, no_update)

    if trigger != "er_add":
        raise PreventUpdate

    errors, data = validate_employee(first, middle, last, designation, contact, birthdate, address)
    if errors:
        # Keep the modal open with the entered values and show the message inside it.
        return (no_update, message_body(errors), "danger", True, *([no_update] * 10))

    if name_taken(data["full_name"]):
        return (no_update, message_body([
            f"{data['full_name']} is already on the roster. "
            "Search for the name in the list to view or edit that record."
        ]), "warning", True, *([no_update] * 10))

    code = make_code()
    try:
        db.modifyDB(
            """INSERT INTO teacher (
                teacher_name, teacher_first_name, teacher_middle_name, teacher_last_name,
                designation, contact_number, birthdate, address, signup_code, employee_active
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)""",
            [data["full_name"], data["first"], data["middle"], data["last"],
             data["designation"], data["contact"], data["birthdate"],
             data["address"], code]
        )
    except psycopg2.errors.UniqueViolation:
        # Two requests added the same name at the same time.
        return (no_update, message_body([
            f"{data['full_name']} is already on the roster."
        ]), "warning", True, *([no_update] * 10))
    except Exception:
        return (no_update, message_body([
            "The employee could not be added. Please try again."
        ]), "danger", True, *([no_update] * 10))

    return (False, "", "danger", False, (refresh or 0) + 1,
            "", "", "", "", None, "",
            f"Employee added. Registration Code: {code}", "success", True)


# =============================================================================
# OPEN/CLOSE EDIT MODAL ONLY ON A REAL EDIT BUTTON CLICK
# =============================================================================

@app.callback(
    [
        Output("er_edit_modal", "is_open"), Output("er_selected_employee", "data"),
        Output("er_edit_first", "value"), Output("er_edit_middle", "value"),
        Output("er_edit_last", "value"), Output("er_edit_designation", "value"),
        Output("er_edit_contact", "value"), Output("er_edit_birthdate", "value"),
        Output("er_edit_address", "value"), Output("er_edit_status", "value"),
        Output("er_edit_alert", "children"), Output("er_edit_alert", "is_open")
    ],
    [Input({"type": "er_edit_button", "index": ALL}, "n_clicks"), Input("er_edit_cancel", "n_clicks")],
    State("currentuserid", "data"),
    prevent_initial_call=True
)
def manage_edit_modal(edit_clicks, cancel_clicks, userid):
    triggered = callback_context.triggered
    if not triggered or not triggered[0].get("value"):
        raise PreventUpdate
    trigger = callback_context.triggered_id

    if trigger == "er_edit_cancel":
        return (False, None, "", "", "", None, "", None, "", None, "", False)

    if not isinstance(trigger, dict) or trigger.get("type") != "er_edit_button":
        raise PreventUpdate
    if not is_principal(userid):
        raise PreventUpdate

    employee_id = int(trigger["index"])
    employee = get_employee(employee_id)
    if employee is None:
        raise PreventUpdate

    return (
        True, employee_id,
        clean_text(employee["first_name"]), clean_text(employee["middle_name"]),
        clean_text(employee["last_name"]), employee["designation"],
        clean_text(employee["contact"]), date_input_value(employee["birthdate"]),
        clean_text(employee["address"]), "1" if bool(employee["active"]) else "0",
        "", False
    )


# =============================================================================
# SAVE EMPLOYEE INFORMATION / EMPLOYMENT STATUS
# =============================================================================

@app.callback(
    [
        Output("er_edit_modal", "is_open", allow_duplicate=True),
        Output("er_edit_alert", "children"),
        Output("er_edit_alert", "color"),
        Output("er_edit_alert", "is_open"),
        Output("er_refresh", "data", allow_duplicate=True),
        Output("er_alert", "children", allow_duplicate=True),
        Output("er_alert", "color", allow_duplicate=True),
        Output("er_alert", "is_open", allow_duplicate=True),
    ],
    Input("er_edit_save", "n_clicks"),
    [
        State("currentuserid", "data"), State("er_selected_employee", "data"),
        State("er_edit_first", "value"), State("er_edit_middle", "value"),
        State("er_edit_last", "value"), State("er_edit_designation", "value"),
        State("er_edit_contact", "value"), State("er_edit_birthdate", "value"),
        State("er_edit_address", "value"), State("er_edit_status", "value"),
        State("er_refresh", "data")
    ],
    prevent_initial_call=True
)
def save_employee(clicks, userid, employee_id, first, middle, last, designation,
                  contact, birthdate, address, status, refresh):
    if not clicks or not is_principal(userid) or not employee_id:
        raise PreventUpdate

    errors, data = validate_employee(
        first, middle, last, designation, contact, birthdate, address, status=status
    )
    if errors:
        return (no_update, message_body(errors), "danger", True,
                no_update, no_update, no_update, no_update)

    current_user = access.get_user(userid)
    current_employee_id = current_user.get("employeeid") if current_user else None
    if employee_id == current_employee_id and (data["designation"] != "principal" or status != "1"):
        return (no_update, message_body([
            "You cannot deactivate your own Principal account or remove your Principal designation."
        ]), "danger", True, no_update, no_update, no_update, no_update)

    if name_taken(data["full_name"], exclude_employee_id=employee_id):
        return (no_update, message_body([
            f"{data['full_name']} is already on the roster. "
            "Search for the name in the list to view or edit that record."
        ]), "warning", True, no_update, no_update, no_update, no_update)

    try:
        db.modifyDB(
            """UPDATE teacher SET
                teacher_name = %s, teacher_first_name = %s, teacher_middle_name = %s,
                teacher_last_name = %s, designation = %s, contact_number = %s,
                birthdate = %s, address = %s, employee_active = %s
            WHERE employee_id = %s""",
            [data["full_name"], data["first"], data["middle"], data["last"],
             data["designation"], data["contact"], data["birthdate"],
             data["address"], status == "1", employee_id]
        )
    except psycopg2.errors.UniqueViolation:
        return (no_update, message_body([
            f"{data['full_name']} is already on the roster."
        ]), "warning", True, no_update, no_update, no_update, no_update)
    except Exception:
        return (no_update, message_body([
            "The employee could not be updated. Please try again."
        ]), "danger", True, no_update, no_update, no_update, no_update)

    return (False, "", "danger", False, (refresh or 0) + 1,
            "Employee information updated successfully.", "success", True)