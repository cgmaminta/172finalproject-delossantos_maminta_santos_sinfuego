
import hashlib

import dash_bootstrap_components as dbc
from dash import dcc, html, callback_context
from dash.dependencies import Input, Output, State
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db
from apps import access


PAGE_PATH = "/profile"


def records(data):
    if data is None:
        return []
    if hasattr(data, "to_dict"):
        return data.to_dict("records")
    if isinstance(data, dict):
        return [data]
    return data


def date_value(value):
    if display_value(value) == "-":
        return ""
    if hasattr(value, "strftime"):
        try:
            return value.strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            return ""
    return str(value)[:10]


def display_value(value):
    """Convert database values (including pandas NaN/NaT) into safe text."""
    if value is None:
        return "-"
    try:
        if value != value:  # NaN / NaT
            return "-"
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    return text if text and text.lower() not in {"nat", "nan", "none"} else "-"


def field(label, value):
    return html.Div([
        html.Div(label, className="fw-semibold text-muted small mb-1"),
        html.Div(
            display_value(value),
            className="border rounded bg-light px-3 py-2",
            style={"minHeight": "40px", "overflowWrap": "anywhere"}
        )
    ], className="mb-3")


def get_employee(employee_id):
    df = db.getDataFromDB(
        """
        SELECT teacher_first_name, teacher_middle_name,
               teacher_last_name, teacher_name, designation,
               contact_number, birthdate, address
        FROM teacher
        WHERE employee_id = %s
        """,
        [employee_id],
        [
            "first_name", "middle_name", "last_name", "teacher_name",
            "designation", "contact_number", "birthdate", "address"
        ]
    )
    return df.iloc[0].to_dict() if df is not None and not df.empty else None


def get_employee_id(userid, user=None):
    """Resolve the employee linked to a login account.

    access.get_user() does not consistently include employee_id, so use the
    users-to-teacher relationship stored in users.employee_id as a fallback.
    """
    if user:
        employee_id = user.get("employeeid") or user.get("employee_id")
        if employee_id is not None:
            return employee_id

    if userid is None:
        return None

    df = db.getDataFromDB(
        """
        SELECT employee_id
        FROM users
        WHERE user_id = %s
          AND COALESCE(user_delete_ind, FALSE) = FALSE
        """,
        [userid],
        ["employee_id"]
    )

    if df is None or df.empty:
        return None

    return df.iloc[0].get("employee_id")


def combined_name(first, middle, last):
    first = (first or "").strip()
    middle = (middle or "").strip()
    last = (last or "").strip()
    given = " ".join(part for part in [first, middle] if part)
    return f"{last}, {given}" if last and given else (last or given)


layout = html.Div([
    dcc.Store(id="prof_refresh", data=0),

    html.H2("My Profile", className="fw-bold text-primary"),
    html.P("Your account details and assigned sections.", className="text-muted"),

    html.Div(id="prof_feedback"),
    html.Div(id="prof_info"),

    # Employee information modal
    dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Edit Employee Information")),
        dbc.ModalBody([
            dbc.Label("First Name"),
            dbc.Input(id="prof_first", className="mb-2"),

            dbc.Label("Middle Name"),
            dbc.Input(id="prof_middle", className="mb-2"),

            dbc.Label("Last Name"),
            dbc.Input(id="prof_last", className="mb-2"),

            dbc.Label("Contact Number"),
            dbc.Input(id="prof_contact", className="mb-2"),

            dbc.Label("Birthday"),
            dbc.Input(id="prof_birthdate", type="date", className="mb-2"),

            dbc.Label("Address"),
            dbc.Textarea(id="prof_address", rows=3),
        ]),
        dbc.ModalFooter([
            dbc.Button("Cancel", id="prof_emp_cancel", color="secondary", outline=True),
            dbc.Button("Save Changes", id="prof_emp_save", color="primary"),
        ])
    ], id="prof_emp_modal", is_open=False, centered=True, backdrop="static"),

    # Account information modal
    dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("Edit Account Information")),
        dbc.ModalBody([
            dbc.Alert(
                id="prof_account_alert",
                is_open=False,
                dismissable=True,
                duration=5000
            ),

            dbc.Label("Username"),
            dbc.Input(id="prof_username", className="mb-3"),

            html.Hr(),
            html.P(
                "Leave the new password fields blank if you only want to update your username.",
                className="text-muted small"
            ),

            dbc.Label("Current Password"),
            dbc.Input(id="prof_current_password", type="password", className="mb-2"),

            dbc.Label("New Password"),
            dbc.Input(id="prof_new_password", type="password", className="mb-2"),

            dbc.Label("Confirm New Password"),
            dbc.Input(id="prof_confirm_password", type="password"),
        ]),
        dbc.ModalFooter([
            dbc.Button("Cancel", id="prof_account_cancel", color="secondary", outline=True),
            dbc.Button("Save Changes", id="prof_account_save", color="primary"),
        ])
    ], id="prof_account_modal", is_open=False, centered=True, backdrop="static"),
])


# =========================================================
# RENDER PROFILE
# =========================================================

@app.callback(
    Output("prof_info", "children"),
    Input("url", "pathname"),
    Input("prof_refresh", "data"),
    Input("currentuserid", "data")
)
def render_profile(pathname, refresh, userid):
    if pathname != PAGE_PATH:
        raise PreventUpdate

    user = access.get_user(userid)
    if user is None:
        return dbc.Alert(
            "Unable to retrieve your profile. Please sign out and sign in again.",
            color="danger"
        )

    employee_id = get_employee_id(userid, user)
    if employee_id is None:
        return dbc.Alert(
            "Your account is not linked to an employee record. Please contact the administrator.",
            color="danger"
        )

    employee = get_employee(employee_id)
    if employee is None:
        return dbc.Alert(
            "Your employee record could not be found. Please contact the administrator.",
            color="danger"
        )

    role = str(user.get("designation") or "").strip().lower()
    designation = access.DESIGNATIONS.get(role, role.replace("_", " ").title() or "-")
    birthdate = date_value(employee.get("birthdate"))
    if birthdate:
        try:
            from datetime import datetime
            birthdate = datetime.strptime(birthdate, "%Y-%m-%d").strftime("%B %d, %Y")
        except (TypeError, ValueError):
            pass

    employee_card = dbc.Card([
        dbc.CardHeader(dbc.Row([
            dbc.Col(html.H5("Employee Information", className="fw-bold mb-0")),
            dbc.Col(
                dbc.Button(
                    "Edit Information", id="prof_emp_edit", color="primary",
                    outline=True, size="sm"
                ),
                width="auto"
            )
        ], align="center")),
        dbc.CardBody([
            field("First Name", employee.get("first_name")),
            field("Middle Name", employee.get("middle_name")),
            field("Last Name", employee.get("last_name")),
            field("Designation", designation),
            field("Contact Number", employee.get("contact_number")),
            field("Birthday", birthdate),
            field("Address", employee.get("address")),
        ])
    ], className="shadow-sm")

    account_card = dbc.Card([
        dbc.CardHeader(dbc.Row([
            dbc.Col(html.H5("Account Information", className="fw-bold mb-0")),
            dbc.Col(
                dbc.Button(
                    "Edit Account", id="prof_account_edit", color="primary",
                    outline=True, size="sm"
                ),
                width="auto"
            )
        ], align="center")),
        dbc.CardBody([
            field("Username", user.get("username")),
            field("Password", "••••••••"),
        ])
    ], className="shadow-sm")

    extra = html.Div()

    if role == "teacher":
        classes = db.getDataFromDB(
            """
            SELECT pc.grade_level, sc.student_section
            FROM student_class sc
            JOIN program_cycle pc ON pc.cycle_id = sc.cycle_id
            WHERE sc.employee_id = %s
              AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
              AND COALESCE(sc.class_archive_ind, FALSE) = FALSE
            ORDER BY pc.grade_level, sc.student_section
            """,
            [employee_id],
            ["grade_level", "student_section"]
        )

        items = []
        if classes is not None and hasattr(classes, "iterrows"):
            for _, row in classes.iterrows():
                grade = display_value(row.get("grade_level"))
                try:
                    grade = str(int(float(grade))) if grade != "-" else "-"
                except (TypeError, ValueError):
                    pass
                section = display_value(row.get("student_section"))
                items.append(dbc.ListGroupItem(f"Grade {grade} - {section}"))

        extra = dbc.Card([
            dbc.CardHeader(html.H5("My Sections", className="fw-bold mb-0")),
            dbc.CardBody(
                dbc.ListGroup(items) if items else
                html.P("No sections assigned yet.", className="text-muted mb-0")
            )
        ], className="shadow-sm mt-4")

    elif role == "principal":
        extra = dbc.Alert(
            "You have access to all modules and sections.",
            color="info", className="mt-4"
        )
    elif role in {"nurse", "coordinator"}:
        extra = dbc.Alert(
            "Your account has administrative module access based on your designation.",
            color="info", className="mt-4"
        )

    return html.Div([
        dbc.Row([
            dbc.Col(employee_card, width=12, lg=6),
            dbc.Col(account_card, width=12, lg=6),
        ], className="g-4 align-items-start"),
        extra
    ], style={"maxWidth": "1200px", "width": "100%"})


# =========================================================
# OPEN / CLOSE EMPLOYEE MODAL
# =========================================================

@app.callback(
    [
        Output("prof_emp_modal", "is_open"),
        Output("prof_first", "value"),
        Output("prof_middle", "value"),
        Output("prof_last", "value"),
        Output("prof_contact", "value"),
        Output("prof_birthdate", "value"),
        Output("prof_address", "value"),
    ],
    [
        Input("prof_emp_edit", "n_clicks"),
        Input("prof_emp_cancel", "n_clicks"),
    ],
    [
        State("currentuserid", "data"),
    ],
    prevent_initial_call=True
)
def toggle_employee_modal(edit_clicks, cancel_clicks, userid):

    trigger = callback_context.triggered_id

    if trigger == "prof_emp_cancel":
        return False, None, None, None, None, None, None

    if trigger != "prof_emp_edit" or not edit_clicks:
        raise PreventUpdate

    user = access.get_user(userid)
    if user is None:
        raise PreventUpdate

    employee_id = get_employee_id(userid, user)
    if employee_id is None:
        raise PreventUpdate

    employee = get_employee(employee_id)
    if employee is None:
        raise PreventUpdate

    return (
        True,
        employee["first_name"] or "",
        employee["middle_name"] or "",
        employee["last_name"] or "",
        employee["contact_number"] or "",
        date_value(employee["birthdate"]),
        employee["address"] or ""
    )


# =========================================================
# SAVE EMPLOYEE INFORMATION
# =========================================================

@app.callback(
    [
        Output("prof_emp_modal", "is_open"),
        Output("prof_feedback", "children"),
        Output("prof_refresh", "data"),
    ],
    Input("prof_emp_save", "n_clicks"),
    [
        State("currentuserid", "data"),
        State("prof_first", "value"),
        State("prof_middle", "value"),
        State("prof_last", "value"),
        State("prof_contact", "value"),
        State("prof_birthdate", "value"),
        State("prof_address", "value"),
        State("prof_refresh", "data"),
    ],
    prevent_initial_call=True
)
def save_employee(
    clicks, userid, first, middle, last, contact, birthdate, address, refresh
):
    if not clicks:
        raise PreventUpdate

    if not first or not first.strip() or not last or not last.strip():
        return True, dbc.Alert(
            "First name and last name are required.",
            color="danger"
        ), refresh

    user = access.get_user(userid)
    if user is None:
        raise PreventUpdate

    employee_id = get_employee_id(userid, user)
    if employee_id is None:
        return True, dbc.Alert(
            "Your account is not linked to an employee record. Please contact the administrator.",
            color="danger"
        ), refresh

    full_name = combined_name(first, middle, last)

    db.modifyDB(
        """
        UPDATE teacher
        SET teacher_first_name = %s,
            teacher_middle_name = %s,
            teacher_last_name = %s,
            teacher_name = %s,
            contact_number = %s,
            birthdate = %s,
            address = %s
        WHERE employee_id = %s
        """,
        [
            first.strip(),
            middle.strip() if middle and middle.strip() else None,
            last.strip(),
            full_name,
            contact.strip() if contact and contact.strip() else None,
            birthdate or None,
            address.strip() if address and address.strip() else None,
            employee_id
        ]
    )

    return False, dbc.Alert(
        "Employee information updated successfully.",
        color="success",
        dismissable=True,
        duration=5000
    ), (refresh or 0) + 1


# =========================================================
# OPEN / CLOSE ACCOUNT MODAL
# =========================================================

@app.callback(
    [
        Output("prof_account_modal", "is_open"),
        Output("prof_username", "value"),
    ],
    [
        Input("prof_account_edit", "n_clicks"),
        Input("prof_account_cancel", "n_clicks"),
    ],
    State("currentuserid", "data"),
    prevent_initial_call=True
)
def toggle_account_modal(edit_clicks, cancel_clicks, userid):

    trigger = callback_context.triggered_id

    if trigger == "prof_account_cancel":
        return False, None

    if trigger != "prof_account_edit" or not edit_clicks:
        raise PreventUpdate

    user = access.get_user(userid)
    if user is None:
        raise PreventUpdate

    return True, user["username"]


# =========================================================
# SAVE USERNAME / PASSWORD
# =========================================================

@app.callback(
    [
        Output("prof_account_alert", "children"),
        Output("prof_account_alert", "color"),
        Output("prof_account_alert", "is_open"),
        Output("prof_account_modal", "is_open"),
        Output("prof_refresh", "data", allow_duplicate=True),
        Output("prof_current_password", "value"),
        Output("prof_new_password", "value"),
        Output("prof_confirm_password", "value"),
    ],
    Input("prof_account_save", "n_clicks"),
    [
        State("currentuserid", "data"),
        State("prof_username", "value"),
        State("prof_current_password", "value"),
        State("prof_new_password", "value"),
        State("prof_confirm_password", "value"),
        State("prof_refresh", "data"),
    ],
    prevent_initial_call=True
)
def save_account(
    clicks, userid, username, current_pw, new_pw, confirm_pw, refresh
):
    if not clicks:
        raise PreventUpdate

    if not username or not username.strip():
        return (
            "Username is required.", "danger", True, True,
            refresh, current_pw, new_pw, confirm_pw
        )

    user = access.get_user(userid)
    if user is None:
        raise PreventUpdate

    changing_password = bool(new_pw or confirm_pw or current_pw)

    if changing_password:
        if not current_pw or not new_pw or not confirm_pw:
            return (
                "Complete all password fields to change your password.",
                "danger", True, True, refresh, current_pw, new_pw, confirm_pw
            )

        if new_pw != confirm_pw:
            return (
                "New passwords do not match.",
                "danger", True, True, refresh, current_pw, new_pw, confirm_pw
            )

        if current_pw == new_pw:
            return (
                "New password must be different from the current password.",
                "danger", True, True, refresh, current_pw, new_pw, confirm_pw
            )

        current_hash = hashlib.sha256(current_pw.encode("utf-8")).hexdigest()
        check = db.getDataFromDB(
            """
            SELECT user_id FROM users
            WHERE user_id = %s AND user_password = %s
            """,
            [userid, current_hash],
            ["user_id"]
        )

        if check is None or check.empty:
            return (
                "Current password is incorrect.",
                "danger", True, True, refresh, "", new_pw, confirm_pw
            )

        new_hash = hashlib.sha256(new_pw.encode("utf-8")).hexdigest()

        db.modifyDB(
            """
            UPDATE users
            SET user_name = %s, user_password = %s
            WHERE user_id = %s
            """,
            [username.strip(), new_hash, userid]
        )

    else:
        db.modifyDB(
            "UPDATE users SET user_name = %s WHERE user_id = %s",
            [username.strip(), userid]
        )

    return (
        "Account information updated successfully.",
        "success", True, False, (refresh or 0) + 1, "", "", ""
    )
