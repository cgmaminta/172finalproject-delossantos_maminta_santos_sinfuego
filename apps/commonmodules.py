import dash_bootstrap_components as dbc
from dash import html


def nav_link(label, icon, href, extra=""):
    return dbc.NavLink(
        [
            html.I(className=f"bi bi-{icon} sidebar-icon"),
            html.Span(label, className="sidebar-label"),
        ],
        href=href,
        className=f"sidebar-link {extra}".strip(),
    )


# >>> CHANGED: the sidebar is now built per user instead of being one fixed navbar.
# Each tuple is (module key, label, icon, link). The module keys match access.py.
MENU = [
    ("home", "Home", "house-fill", "/home"),
    ("health", "Health Records", "card-checklist",
     "/school_health_records/health_records_management"),
    ("daily_log", "Daily Log", "calendar-check", "/daily_log/daily_log_management"),
    ("class_profiles", "Class Profiles", "people", "/class_profiles/class_profiles_management"),
    ("meal_plans", "Meal Plans", "basket", "/meal_plans/meal_plans_management"),
    ("reports", "Reports", "bar-chart-line", "/reports/report"),
    ("users", "Employee Roster", "person-gear", "/user_management"),
    ("profile", "My Profile", "person-circle", "/profile"),
]


def build_navbar(designation):
    # Imported here to avoid a circular import
    from apps import access

    allowed = access.ACCESS.get(designation, [])

    links = []
    for key, label, icon, href in MENU:
        if key in allowed:
            links.append(nav_link(label, icon, href))

    return html.Div(
        [
            html.Div(
                [
                    html.Span(html.I(className="bi bi-list"), className="sidebar-toggle"),
                    html.Span("Feeding Program DBMS", className="sidebar-brand"),
                ],
                className="sidebar-header",
            ),
            *links,
            nav_link("Logout", "box-arrow-right", "/logout", extra="sidebar-logout"),
        ],
        className="app-sidebar",
    )