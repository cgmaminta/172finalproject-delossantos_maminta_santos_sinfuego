import webbrowser

import dash
import dash_bootstrap_components as dbc
# >>> CHANGED: added no_update
from dash import dcc, html, Input, Output, State, no_update
from dash.exceptions import PreventUpdate

from app import app
from apps import commonmodules as cm
# >>> ADDED: access control, profile page and employee roster page
from apps import access, profile, user_management
from apps import home, signup, login

from apps.class_profiles import class_profiles_management
from apps.student_details import student_details_management, student_details_management_profile
from apps.daily_log import daily_log_management, daily_log_management_profile
from apps.meal_plans import meal_plans_management
from apps.school_health_records import health_records_management, health_records_management_profile, student_health_records
from apps.reports import report


CONTENT_STYLE = {
    "margin-top": "1em",
    "margin-left": "1em",
    "margin-right": "1em",
    "padding": "1em 1em",
}


app.layout = html.Div(
    [
        dcc.Location(id="url", refresh=True),

        # Login/session data
        dcc.Store(id="sessionlogout", data=True, storage_type="session"),
        dcc.Store(id="currentuserid", data=-1, storage_type="session"),
        dcc.Store(id="currentrole", data=-1, storage_type="session"),

        # Navigation bar
        # >>> CHANGED: starts empty. The render_navbar callback below fills it
        # depending on who is logged in (it was html.Div(cm.navbar, id="navbar_div")).
        html.Div(id="navbar_div"),

        # >>> ADDED: role indicator, top right on every page (empty when logged out)
        html.Div(id="role_badge", className="role-badge"),

        # Selected page is rendered here
        html.Div(id="page_content", className="m-2 p-2"),
    ]
)


# >>> ADDED: builds the sidebar based on the logged-in user's designation
@app.callback(
    Output("navbar_div", "children"),
    Input("currentuserid", "data"),
)
def render_navbar(userid):
    user = access.get_user(userid)

    if user is None:
        return cm.build_navbar(None)

    return cm.build_navbar(user["designation"])


# >>> ADDED: shows "You are viewing as: [Role]" on every page
@app.callback(
    Output("role_badge", "children"),
    Input("currentuserid", "data"),
)
def show_role_badge(userid):
    user = access.get_user(userid)
    if user is None:
        return ""
    label = access.DESIGNATIONS.get(user["designation"], "Staff")
    return html.Span(["You are viewing as: ", html.Strong(label)])


@app.callback(
    [
        Output("page_content", "children"),
        Output("sessionlogout", "data"),
        Output("navbar_div", "className"),
        # >>> ADDED: displaypage now also resets the user id on /logout
        Output("currentuserid", "data", allow_duplicate=True),
    ],
    [
        Input("url", "pathname"),
        # Re-render the page whenever the logged-in user changes (login/logout)
        Input("currentuserid", "data"),
    ],
    [
        State("sessionlogout", "data"),
    ],
    # >>> ADDED: required because currentuserid is also written by login.py
    prevent_initial_call="initial_duplicate",
)
def displaypage(pathname, userid, sessionlogout):
    ctx = dash.callback_context
    if not ctx.triggered:
        raise PreventUpdate

    eventid = ctx.triggered[0]["prop_id"].split(".")[0]
    if eventid not in ("url", "currentuserid"):
        raise PreventUpdate

    # >>> ADDED: look the user up in the database.
    # None means the user is logged out, deleted, or marked inactive
    # by the principal in the Employee Roster.
    user = access.get_user(userid)
    if user is None:
        userid = -1

    if userid is None or userid < 0:  # User is logged out
        if pathname in ["/", "/logout"]:
            returnlayout = login.layout
        elif pathname == "/signup":
            returnlayout = signup.layout
        else:
            returnlayout = "404: request not found"

    else:
        if pathname == "/logout":
            returnlayout = login.layout
            sessionlogout = True

        # Logged-in users who open /signup go to home instead of a 404
        elif pathname == "/signup":
            returnlayout = home.layout

        # >>> ADDED: blocks pages that the user's designation is not allowed to open
        elif not access.can_access(user["designation"], pathname):
            returnlayout = dbc.Alert(
                "You do not have access to this page.",
                color="danger",
                className="m-4",
            )

        elif pathname in ["/", "/home"]:
            returnlayout = home.layout

        # >>> ADDED: profile page and employee roster page
        elif pathname == "/profile":
            returnlayout = profile.layout

        elif pathname == "/user_management":
            returnlayout = user_management.layout

        elif pathname == "/reports/report":
            returnlayout = report.layout

        # School health records
        elif pathname == "/school_health_records/health_records_management":
            returnlayout = health_records_management.layout

        elif pathname and pathname.startswith(
            "/school_health_records/health_records_management_profile/"
        ):
            returnlayout = health_records_management_profile.layout

        elif pathname and pathname.startswith(
            "/school_health_records/student_health_records/"
        ):
            returnlayout = student_health_records.layout

        # Class Profiles main page
        elif pathname == "/class_profiles/class_profiles_management":
            returnlayout = class_profiles_management.layout

        # Individual class page. The class ID is included at the end of the URL.
        # Example: /student-details/12
        elif pathname and pathname.startswith("/student-details/"):
            returnlayout = student_details_management_profile.layout

        elif pathname == "/daily_log/daily_log_management":
            returnlayout = daily_log_management.layout

        elif pathname == "/daily_log/daily_log_management_profile":
            returnlayout = daily_log_management_profile.layout

        elif pathname == "/meal_plans/meal_plans_management":
            returnlayout = meal_plans_management.layout

        else:
            returnlayout = "404: request not found"

    # Determine whether the session should be treated as logged out.
    logout_conditions = [
        pathname == "/logout",
        userid is None,
        userid == -1,
        not userid,
    ]
    sessionlogout = any(logout_conditions)

    # Hide the navbar when logged out.
    navbar_classname = "d-none" if sessionlogout else ""

    # >>> ADDED: on /logout, clear the stored user id; otherwise leave it alone
    new_userid = -1 if pathname == "/logout" else no_update

    # >>> CHANGED: returns 4 values now (added new_userid)
    return [returnlayout, sessionlogout, navbar_classname, new_userid]


# >>> REMOVED: the old reset_user_on_logout callback is gone,
# since displaypage now does the reset itself.


if __name__ == "__main__":
    webbrowser.open("http://127.0.0.1:8050/", new=0, autoraise=True)
    app.run(debug=False)