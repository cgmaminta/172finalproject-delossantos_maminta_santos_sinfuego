from datetime import date, datetime, timedelta

import dash_bootstrap_components as dbc
from dash import dcc, html, Input, Output, State, ALL, callback_context, no_update
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db
from apps import access


# ---------------------------------------------------------------------------
# Embedded CSS (kept in this Python module)
# ---------------------------------------------------------------------------

MEAL_PLANS_CSS = """
/* Plan / Meals navigation */
.mp-navigation-tabs .tab {
    min-height: 42px !important;
    transition: background-color 180ms ease, color 180ms ease;
}

.mp-navigation-tabs .tab--selected {
    background-color: #0A3323 !important;
    color: #FFFFFF !important;
    border-top: 3px solid #839958 !important;
}

.mp-navigation-tabs .tab:hover,
.mp-navigation-tabs .tab--selected:hover {
    background-color: #839958 !important;
    color: #FFFFFF !important;
}

.mp-navigation-tabs .tab:hover * {
    color: #FFFFFF !important;
}

/* Separate header and individual meal cards */
.mp-catalog-header-card {
    background-color: #839958 !important;
    color: #FFFFFF !important;
    border: 1px solid #839958 !important;
    border-radius: 0.65rem !important;
    margin-bottom: 0.65rem;
}

.mp-catalog-grid {
    display: grid;
    grid-template-columns: 22% 19% 17% 25% 17%;
    align-items: center;
    column-gap: 0;
}

.mp-catalog-header-grid {
    font-weight: 700;
    color: #FFFFFF;
}

.mp-catalog-header-grid > div {
    padding: 0.35rem 0.5rem;
}

.mp-catalog-row-card {
    background: #FFFFFF !important;
    border: 1px solid #D8DDD2 !important;
    border-radius: 0.55rem !important;
    margin-bottom: 0.55rem;
}

.mp-catalog-row-grid > div {
    padding: 0.8rem 0.5rem;
    min-width: 0;
    overflow-wrap: anywhere;
}

@media (max-width: 768px) {
    .mp-catalog-header-card,
    .mp-catalog-row-card {
        min-width: 700px;
    }
}

"""

if "meal-plans-inline-css" not in app.index_string:
    app.index_string = app.index_string.replace(
        "</head>",
        f"<style id='meal-plans-inline-css'>{MEAL_PLANS_CSS}</style>\n</head>"
    )


PAGE_PATH = "/meal_plans/meal_plans_management"

CATEGORIES = [
    "Vegetables",
    "Meat & Protein",
    "Soup",
    "Fruits / Dessert",
]

CATEGORY_COLORS = {
    "Vegetables": "#25834A",       # green
    "Meat & Protein": "#C43D3D",   # red
    "Soup": "#C49A16",             # yellow / gold
    "Fruits / Dessert": "#2878C7", # blue
}


def _category_color(category):
    return CATEGORY_COLORS.get(category, "#839958")


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def _connect():
    return db.getdblocation()


def _get_allergens():
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT allergen_id, allergen_name FROM allergen ORDER BY allergen_name")
        return cur.fetchall()
    finally:
        conn.close()


def _get_active_meals(category=None):
    conn = _connect()
    try:
        cur = conn.cursor()
        if category:
            cur.execute(
                """
                SELECT m.meal_id, m.meal_name, m.meal_category, m.calories,
                       COALESCE(string_agg(a.allergen_name, ', ' ORDER BY a.allergen_name), '') AS allergens
                FROM meal m
                LEFT JOIN meal_allergen ma ON ma.meal_id = m.meal_id
                LEFT JOIN allergen a ON a.allergen_id = ma.allergen_id
                WHERE m.meal_active = TRUE AND m.meal_category = %s
                GROUP BY m.meal_id
                ORDER BY m.meal_name
                """,
                (category,),
            )
        else:
            cur.execute(
                """
                SELECT m.meal_id, m.meal_name, m.meal_category, m.calories,
                       COALESCE(string_agg(a.allergen_name, ', ' ORDER BY a.allergen_name), '') AS allergens
                FROM meal m
                LEFT JOIN meal_allergen ma ON ma.meal_id = m.meal_id
                LEFT JOIN allergen a ON a.allergen_id = ma.allergen_id
                WHERE m.meal_active = TRUE
                GROUP BY m.meal_id
                ORDER BY m.meal_category, m.meal_name
                """
            )
        return cur.fetchall()
    finally:
        conn.close()


def _get_week_rows(week_start):
    """Return one row per date/category, including days with no saved plan."""
    conn = _connect()
    try:
        cur = conn.cursor()
        rows = []
        for offset in range(7):
            service_date = week_start + timedelta(days=offset)
            cur.execute(
                """
                SELECT mp.plan_id, mpd.meal_id, m.meal_name, m.meal_category,
                       m.calories,
                       COALESCE(string_agg(a.allergen_name, ', ' ORDER BY a.allergen_name), '') AS allergens
                FROM meal_plan mp
                LEFT JOIN meal_plan_details mpd ON mpd.plan_id = mp.plan_id
                LEFT JOIN meal m ON m.meal_id = mpd.meal_id
                LEFT JOIN meal_allergen ma ON ma.meal_id = m.meal_id
                LEFT JOIN allergen a ON a.allergen_id = ma.allergen_id
                WHERE mp.effective_date::date = %s
                  AND mp.plan_delete_ind = FALSE
                GROUP BY mp.plan_id, mpd.meal_id, m.meal_name, m.meal_category, m.calories
                """,
                (service_date,),
            )
            day_rows = cur.fetchall()
            by_category = {}
            for row in day_rows:
                if row[3]:
                    by_category[row[3]] = {
                        "meal_id": row[1],
                        "meal_name": row[2],
                        "calories": row[4],
                        "allergens": row[5] or "",
                    }
            rows.append((service_date, by_category))
        return rows
    finally:
        conn.close()


def _get_assigned_categories(service_date):
    """Return categories already assigned to a specific service date."""
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT DISTINCT meal_category
            FROM meal_plan_details mpd
            JOIN meal_plan mp ON mp.plan_id = mpd.plan_id
            WHERE mp.effective_date::date = %s
              AND mp.plan_delete_ind = FALSE
            """,
            (date.fromisoformat(service_date),),
        )
        return {row[0] for row in cur.fetchall() if row[0]}
    finally:
        conn.close()


def _get_meal_details(meal_id):
    """Fetch one active catalog meal, including its allergen IDs."""
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT meal_id, meal_name, meal_category, calories
            FROM meal
            WHERE meal_id = %s AND meal_active = TRUE
            """,
            (int(meal_id),),
        )
        meal = cur.fetchone()
        if not meal:
            raise ValueError("That meal is no longer active.")
        cur.execute(
            "SELECT allergen_id FROM meal_allergen WHERE meal_id = %s ORDER BY allergen_id",
            (int(meal_id),),
        )
        allergens = [row[0] for row in cur.fetchall()]
        return meal, allergens
    finally:
        conn.close()


def _update_meal(meal_id, meal_name, category, calories, allergen_ids):
    """Update a catalog meal and replace its allergen associations."""
    if not meal_name or not meal_name.strip():
        raise ValueError("Enter a meal name.")
    if category not in CATEGORIES:
        raise ValueError("Select a valid meal category.")
    if calories is None or str(calories).strip() == "":
        raise ValueError("Enter calories per serving.")

    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE meal
            SET meal_name = %s, meal_category = %s, calories = %s, updated_at = NOW()
            WHERE meal_id = %s AND meal_active = TRUE
            """,
            (meal_name.strip(), category, float(calories), int(meal_id)),
        )
        if cur.rowcount == 0:
            raise ValueError("That meal is no longer active.")
        cur.execute(
            """
            SELECT 1
            FROM meal_plan_details target
            JOIN meal_plan_details other
              ON other.plan_id = target.plan_id
             AND other.meal_category = %s
             AND other.meal_id <> target.meal_id
            WHERE target.meal_id = %s
            LIMIT 1
            """,
            (category, int(meal_id)),
        )
        if cur.fetchone():
            raise ValueError(
                "This meal is already assigned on a day that has another meal in the selected category. "
                "Remove or change that conflicting assignment before changing the category."
            )
        cur.execute(
            "UPDATE meal_plan_details SET meal_category = %s WHERE meal_id = %s",
            (category, int(meal_id)),
        )
        cur.execute("DELETE FROM meal_allergen WHERE meal_id = %s", (int(meal_id),))
        for allergen_id in allergen_ids or []:
            cur.execute(
                "INSERT INTO meal_allergen (meal_id, allergen_id) VALUES (%s, %s)",
                (int(meal_id), int(allergen_id)),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _save_meal_and_assignment(context, mode, selected_meal, meal_name,
                              category, calories, allergen_ids):
    """Create/select a meal and optionally assign it to a service date."""
    conn = _connect()
    try:
        cur = conn.cursor()

        if mode == "new":
            if not meal_name or not meal_name.strip():
                raise ValueError("Enter a meal name.")
            if category not in CATEGORIES:
                raise ValueError("Select a valid meal category.")
            if calories is None or str(calories).strip() == "":
                raise ValueError("Enter calories per serving.")

            cur.execute(
                """
                INSERT INTO meal (meal_name, meal_category, calories, meal_active)
                VALUES (%s, %s, %s, TRUE)
                RETURNING meal_id
                """,
                (meal_name.strip(), category, float(calories)),
            )
            meal_id = cur.fetchone()[0]

            for allergen_id in allergen_ids or []:
                cur.execute(
                    "INSERT INTO meal_allergen (meal_id, allergen_id) VALUES (%s, %s)",
                    (meal_id, int(allergen_id)),
                )
        else:
            if not selected_meal:
                raise ValueError("Select a meal.")
            meal_id = int(selected_meal)
            cur.execute(
                "SELECT meal_category FROM meal WHERE meal_id = %s AND meal_active = TRUE",
                (meal_id,),
            )
            found = cur.fetchone()
            if not found:
                raise ValueError("That meal is no longer active.")
            if context.get("mode") == "plan" and found[0] != context.get("category"):
                raise ValueError("The selected meal does not match this day's category.")

        if context.get("mode") == "plan":
            service_date = date.fromisoformat(context["date"])
            # Reuse an existing active daily plan; otherwise create one.
            cur.execute(
                """
                SELECT plan_id FROM meal_plan
                WHERE effective_date::date = %s AND plan_delete_ind = FALSE
                ORDER BY plan_id LIMIT 1
                """,
                (service_date,),
            )
            plan = cur.fetchone()
            if plan:
                plan_id = plan[0]
            else:
                cur.execute(
                    """
                    INSERT INTO meal_plan (effective_date, plan_delete_ind)
                    VALUES (%s, FALSE)
                    RETURNING plan_id
                    """,
                    (service_date,),
                )
                plan_id = cur.fetchone()[0]

            cur.execute(
                """
                INSERT INTO meal_plan_details (plan_id, meal_id, meal_category)
                VALUES (%s, %s, %s)
                ON CONFLICT (plan_id, meal_category)
                DO UPDATE SET meal_id = EXCLUDED.meal_id
                """,
                (plan_id, meal_id, context["category"]),
            )

        conn.commit()
        return meal_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()



def _remove_meal_from_plan(service_date, category):
    """Remove one category assignment from a single service date."""
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            DELETE FROM meal_plan_details mpd
            USING meal_plan mp
            WHERE mp.plan_id = mpd.plan_id
              AND mp.effective_date::date = %s
              AND mp.plan_delete_ind = FALSE
              AND mpd.meal_category = %s
            """,
            (date.fromisoformat(service_date), category),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _delete_meal(meal_id):
    """Remove a meal from the active catalog without breaking historical plan references."""
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE meal SET meal_active = FALSE, updated_at = NOW() WHERE meal_id = %s",
            (int(meal_id),),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

def _day_panel(service_date, meals, edit_mode=False, can_edit=True):
    """Render one daily card; teachers receive a read-only version."""
    category_blocks = []
    for category in CATEGORIES:
        meal = meals.get(category)
        if meal:
            description = f'{meal["meal_name"]} · {meal["calories"]:g} kcal'
            if meal["allergens"]:
                description += f' · Allergens: {meal["allergens"]}'
            value = html.Div(description, className="small")
        else:
            value = html.Div("Not assigned", className="small text-muted")

        category_blocks.append(
            html.Div(
                [
                    html.Div(category, className="fw-semibold mb-1",
                             style={"fontSize": "0.82rem", "color": _category_color(category)}),
                    value,
                    dbc.Button(
                        "Change meal",
                        id={"type": "mp_edit_assigned_meal", "date": service_date.isoformat(), "category": category},
                        color="danger", outline=True, size="sm", className="mt-2",
                        style={"display": "inline-block" if can_edit and edit_mode and meal else "none"},
                    ),
                ],
                className="py-2",
                style={"borderBottom": "1px solid #E7E9E2", "minHeight": "3.8rem"},
            )
        )

    return dbc.Card(
        [
            dbc.CardHeader(
                [
                    html.Div(service_date.strftime("%A"),
                             style={"fontSize": "0.78rem", "fontWeight": "700",
                                    "letterSpacing": "0.04em", "textTransform": "uppercase",
                                    "color": "#FFFFFF"}),
                    html.Div(service_date.strftime("%b %d, %Y"),
                             style={"fontSize": "1.05rem", "fontWeight": "700",
                                    "color": "#FFFFFF"}),
                ],
                style={"backgroundColor": "#839958", "borderBottom": "1px solid #6F8349",
                       "padding": "0.85rem 0.75rem"},
            ),
            dbc.CardBody(
                [
                    *category_blocks,
                    dbc.Button(
                        "Add Meal",
                        id={"type": "mp_add_meal_day", "date": service_date.isoformat()},
                        color="primary", outline=True, size="sm", className="w-100 mt-3",
                        style={"display": "block" if can_edit else "none"},
                    ),
                    dbc.Button(
                        "Done Editing" if edit_mode else "Edit Plan",
                        id={"type": "mp_toggle_plan_edit", "date": service_date.isoformat()},
                        color="danger", outline=False, size="sm", className="w-100 mt-2",
                        style={"display": "block" if can_edit else "none"},
                    ),
                ],
                style={"padding": "0.65rem 0.75rem"},
            ),
        ],
        className="h-100 shadow-sm",
        style={"border": "1px solid #D8DDD2", "borderRadius": "0.65rem",
               "overflow": "hidden", "backgroundColor": "#FFFFFF"},
    )


layout = html.Div(
    [
        dcc.Store(id="mp_selected_date", data=date.today().isoformat()),
        dcc.Store(id="mp_modal_context", data={}),
        dcc.Store(id="mp_refresh", data=0),
        dcc.Store(id="mp_plan_edit_mode", data=False),
        html.Div(
            [
                html.H2("Meal Plans", className="fw-bold mb-1",
                        style={"color": "#0A3323", "fontSize": "2rem"}),
                html.P(
                    "Create and organize weekly menus by assigning meals to each day of the feeding program.",
                    className="text-muted mb-3",
                    style={"fontSize": "1rem"},
                ),
            ],
            className="mb-3",
        ),
        html.Div(id="mp_access_notice", className="mb-3"),
        dcc.Tabs(
            id="mp_tabs",
            value="plan",
            className="mp-navigation-tabs",
            colors={"border": "#D8DDD2", "primary": "#0A3323", "background": "#F0EED8"},
            children=[
                dcc.Tab(label="Plan", value="plan",
                        className="mp-navigation-tab",
                        style={"padding": "9px 18px", "height": "42px", "lineHeight": "22px",
                               "transition": "background-color 180ms ease, color 180ms ease"},
                        selected_style={"padding": "9px 18px", "height": "42px", "lineHeight": "22px",
                                        "backgroundColor": "#0A3323", "color": "#FFFFFF",
                                        "borderTop": "3px solid #839958"}),
                dcc.Tab(label="Meals", value="meals",
                        className="mp-navigation-tab",
                        style={"padding": "9px 18px", "height": "42px", "lineHeight": "22px",
                               "transition": "background-color 180ms ease, color 180ms ease"},
                        selected_style={"padding": "9px 18px", "height": "42px", "lineHeight": "22px",
                                        "backgroundColor": "#0A3323", "color": "#FFFFFF",
                                        "borderTop": "3px solid #839958"}),
            ],
        ),
        html.Div(
            id="mp_plan_tab",
            children=[
                html.Div(
                    [
                        dbc.Button("‹ Previous", id="mp_previous_week", color="secondary", outline=True, size="sm"),
                        dbc.Button("Next ›", id="mp_next_week", color="success", outline=False, size="sm"),
                        dcc.DatePickerSingle(
                            id="mp_date_picker",
                            date=date.today().isoformat(),
                            display_format="MMM D, YYYY",
                            placeholder="Jump to date",
                        ),
                        dbc.Button("New Week", id="mp_new_week", color="primary", outline=True, size="sm"),
                    ],
                    className="d-flex align-items-center flex-wrap gap-2 my-3",
                ),
                html.Div(
                    id="mp_week_label",
                    className="fw-bold mb-3",
                    style={"color": "#0A3323", "fontSize": "1.15rem"},
                ),
                html.Div(
                    id="mp_week_content",
                    style={
                        "display": "grid",
                        "gridTemplateColumns": "repeat(7, minmax(0, 1fr))",
                        "gap": "0.75rem",
                        "alignItems": "stretch",
                        "width": "100%",
                        "overflowX": "auto",
                        "paddingBottom": "0.5rem",
                    },
                ),
            ],
        ),
        html.Div(
            id="mp_meals_tab",
            children=[
                html.Div(
                    [
                        dbc.Input(id="mp_meal_search", placeholder="Search meals...", type="search"),
                        dcc.Dropdown(
                            id="mp_meal_category_filter",
                            options=[{"label": c, "value": c} for c in CATEGORIES],
                            placeholder="All categories",
                            clearable=True,
                        ),
                        dbc.Button("Add New Meal", id="mp_catalog_add", color="primary", outline=True),
                    ],
                    className="d-flex flex-wrap gap-2 my-3",
                ),
                html.Div(id="mp_catalog_table"),
            ],
            style={"display": "none"},
        ),
        dbc.Modal(
            [
                dbc.ModalHeader(dbc.ModalTitle(id="mp_modal_title", children="Add Meal")),
                dbc.ModalBody(
                    [
                        html.Div(id="mp_modal_category_label", className="text-muted mb-3"),
                        html.Div(
                            [
                                dbc.Label("Meal category"),
                                dcc.Dropdown(
                                    id="mp_plan_category",
                                    options=[{"label": c, "value": c} for c in CATEGORIES],
                                    placeholder="Choose a category first",
                                    clearable=False,
                                ),
                            ],
                            id="mp_plan_category_wrap",
                            className="mb-3",
                        ),
                        dbc.Label("Choose a meal"),
                        dbc.RadioItems(
                            id="mp_meal_mode",
                            options=[
                                {"label": "Select an existing meal", "value": "existing"},
                                {"label": "Create a new meal", "value": "new"},
                            ],
                            value="existing",
                            inline=False,
                            className="mb-3",
                        ),
                        html.Div(
                            [
                                dbc.Label("Existing meal"),
                                dcc.Dropdown(id="mp_existing_meal", options=[], placeholder="Select a meal"),
                            ],
                            id="mp_existing_wrap",
                            className="mb-3",
                        ),
                        html.Div(
                            [
                                dbc.Label("Meal name"),
                                dbc.Input(id="mp_new_meal_name", placeholder="e.g. Chicken tinola", className="mb-2"),
                                html.Div(
                                    [
                                        dbc.Label("Category"),
                                        dcc.Dropdown(
                                            id="mp_new_meal_category",
                                            options=[{"label": c, "value": c} for c in CATEGORIES],
                                            placeholder="Select category",
                                            className="mb-2",
                                        ),
                                    ],
                                    id="mp_new_category_wrap",
                                ),
                                dbc.Label("Calories per serving (kcal)"),
                                dbc.Input(id="mp_new_meal_calories", type="number", min=0, step="any", className="mb-2"),
                                dbc.Label("Possible allergens"),
                                dcc.Dropdown(id="mp_new_meal_allergens", options=[], multi=True,
                                             placeholder="Search and select allergens"),
                            ],
                            id="mp_new_wrap",
                            style={"display": "none"},
                        ),
                        html.Div(id="mp_modal_message", className="mt-3"),
                    ]
                ),
                dbc.ModalFooter(
                    [
                        dbc.Button("Delete", id="mp_modal_delete", color="danger", outline=True,
                                   className="me-auto", style={"display": "none"}),
                        dbc.Button("Cancel", id="mp_modal_cancel", color="secondary", outline=True),
                        dbc.Button("Save", id="mp_modal_save", color="primary"),
                    ]
                ),
            ],
            id="mp_meal_modal",
            is_open=False,
            size="lg",
            centered=True,
        ),
    ]
)


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------

@app.callback(
    Output("mp_plan_tab", "style"),
    Output("mp_meals_tab", "style"),
    Input("mp_tabs", "value"),
)
def toggle_tabs(active_tab):
    if active_tab == "meals":
        return {"display": "none"}, {"display": "block"}
    return {"display": "block"}, {"display": "none"}


@app.callback(
    Output("mp_selected_date", "data"),
    Output("mp_date_picker", "date"),
    Input("mp_previous_week", "n_clicks"),
    Input("mp_next_week", "n_clicks"),
    Input("mp_new_week", "n_clicks"),
    Input("mp_date_picker", "date"),
    State("mp_selected_date", "data"),
    prevent_initial_call=True,
)
def navigate_week(previous, next_week, new_week, picked_date, selected_date):
    triggered = callback_context.triggered_id
    current = date.fromisoformat(selected_date) if selected_date else date.today()
    if triggered == "mp_previous_week":
        new_date = current - timedelta(days=7)
    elif triggered in ("mp_next_week", "mp_new_week"):
        new_date = current + timedelta(days=7)
    elif triggered == "mp_date_picker" and picked_date:
        new_date = date.fromisoformat(picked_date)
    else:
        raise PreventUpdate
    return new_date.isoformat(), new_date.isoformat()


@app.callback(
    Output("mp_week_label", "children"),
    Output("mp_week_content", "children"),
    Input("mp_selected_date", "data"),
    Input("mp_refresh", "data"),
    Input("mp_plan_edit_mode", "data"),
    State("currentuserid", "data"),
)
def render_week(selected_date, refresh, edit_mode, userid):
    selected = date.fromisoformat(selected_date) if selected_date else date.today()
    week_start = selected - timedelta(days=selected.weekday())
    week_end = week_start + timedelta(days=6)
    try:
        user = access.get_user(userid)
        can_edit = user is not None and user.get("designation") != "teacher"
        days = _get_week_rows(week_start)
        panels = [_day_panel(day, meals, edit_mode, can_edit) for day, meals in days]
        return f"Week of {week_start.strftime('%B %d')} – {week_end.strftime('%B %d, %Y')}", panels
    except Exception as exc:
        return "Weekly meal plan", dbc.Alert(f"Could not load meal plans: {exc}", color="danger")


@app.callback(
    Output("mp_plan_edit_mode", "data"),
    Input({"type": "mp_toggle_plan_edit", "date": ALL}, "n_clicks"),
    State("mp_plan_edit_mode", "data"),
    State("currentuserid", "data"),
    prevent_initial_call=True,
)
def toggle_plan_edit_mode(n_clicks, edit_mode, userid):
    if not any(n_clicks or []):
        raise PreventUpdate
    user = access.get_user(userid)
    if user is None or user.get("designation") == "teacher":
        raise PreventUpdate
    return not bool(edit_mode)


@app.callback(
    Output("mp_meal_modal", "is_open"),
    Output("mp_modal_context", "data"),
    Output("mp_modal_category_label", "children"),
    Output("mp_existing_meal", "options"),
    Output("mp_existing_meal", "value"),
    Output("mp_plan_category", "options"),
    Output("mp_plan_category", "value"),
    Output("mp_new_meal_category", "value"),
    Output("mp_meal_mode", "value"),
    Output("mp_new_meal_name", "value"),
    Output("mp_new_meal_calories", "value"),
    Output("mp_new_meal_allergens", "value"),
    Output("mp_modal_title", "children"),
    Output("mp_modal_message", "children"),
    Output("mp_modal_delete", "style"),
    Input({"type": "mp_add_meal_day", "date": ALL}, "n_clicks"),
    Input("mp_catalog_add", "n_clicks"),
    Input("mp_modal_cancel", "n_clicks"),
    Input("mp_modal_delete", "n_clicks"),
    Input({"type": "mp_edit_assigned_meal", "date": ALL, "category": ALL}, "n_clicks"),
    Input({"type": "mp_edit_catalog_meal", "meal_id": ALL}, "n_clicks"),
    State("mp_selected_date", "data"),
    State("currentuserid", "data"),
    prevent_initial_call=True,
)
def open_or_close_modal(add_day_clicks, catalog_click, cancel_click, delete_click,
                        edit_assignment_clicks, edit_catalog_clicks, selected_date, userid):
    triggered = callback_context.triggered_id

    hidden_delete = {"display": "none"}
    visible_delete = {"display": "inline-block"}

    if triggered == "mp_modal_delete":
        # The delete action is handled in its own callback below.
        raise PreventUpdate

    if triggered != "mp_modal_cancel":
        user = access.get_user(userid)
        if user is None or user.get("designation") == "teacher":
            raise PreventUpdate

    if triggered == "mp_modal_cancel":
        if not cancel_click:
            raise PreventUpdate
        return (False, no_update, no_update, no_update, no_update, no_update,
                no_update, no_update, no_update, no_update, no_update, no_update,
                no_update, "", hidden_delete)

    if triggered == "mp_catalog_add":
        if not catalog_click:
            raise PreventUpdate
        return (True, {"mode": "catalog"}, "Register a meal in the catalog.",
                [], None, [], None, None, "new", None, None, [], "Add Meal", "", hidden_delete)

    if isinstance(triggered, dict) and triggered.get("type") == "mp_add_meal_day":
        if not any(item.get("value") for item in callback_context.triggered):
            raise PreventUpdate
        service_date = triggered.get("date") or selected_date
        context = {"mode": "plan", "date": service_date}
        try:
            assigned = _get_assigned_categories(service_date)
            available = [c for c in CATEGORIES if c not in assigned]
            category_options = [{"label": c, "value": c} for c in available]
        except Exception as exc:
            category_options = []
            return (True, context, "Select a category for this day.", [], None, [], None,
                    None, "existing", None, None, [], "Add Meal", dbc.Alert(str(exc), color="danger"), hidden_delete)
        if not available:
            return (False, no_update, no_update, no_update, no_update, no_update,
                    no_update, no_update, no_update, no_update, no_update, no_update,
                    no_update, dbc.Alert("All meal categories already have an assignment for this day.", color="info"), hidden_delete)
        return (True, context, "Select an available category, then choose or create a meal.",
                [], None, category_options, None, None, "existing", None, None, [], "Add Meal", "", hidden_delete)

    if isinstance(triggered, dict) and triggered.get("type") == "mp_edit_assigned_meal":
        if not any(item.get("value") for item in callback_context.triggered):
            raise PreventUpdate
        service_date = triggered["date"]
        category = triggered["category"]
        context = {"mode": "plan", "date": service_date, "category": category, "editing": True}
        try:
            meals = _get_active_meals(category)
            options = [{"label": f"{m[1]} · {m[3]:g} kcal", "value": m[0]} for m in meals]
            # Determine the currently assigned meal for this category.
            day_meals = _get_week_rows(date.fromisoformat(service_date))[0][1]
            current_meal = day_meals.get(category, {}).get("meal_id")
            return (True, context, f"Change the {category} meal for {date.fromisoformat(service_date).strftime('%A, %B %d, %Y')}.",
                    options, current_meal, [{"label": category, "value": category}], category,
                    None, "existing", None, None, [], "Edit Plan Meal", "", visible_delete)
        except Exception as exc:
            return (False, no_update, no_update, no_update, no_update, no_update,
                    no_update, no_update, no_update, no_update, no_update, no_update,
                    no_update, dbc.Alert(f"Could not load the assigned meal: {exc}", color="danger"), hidden_delete)

    if isinstance(triggered, dict) and triggered.get("type") == "mp_edit_catalog_meal":
        if not any(item.get("value") for item in callback_context.triggered):
            raise PreventUpdate
        meal_id = triggered["meal_id"]
        try:
            meal, allergens = _get_meal_details(meal_id)
            return (True, {"mode": "catalog_edit", "meal_id": meal_id},
                    "Update the meal details in the catalog.", [], None, [], None,
                    meal[2], "new", meal[1], meal[3], allergens, "Edit Meal", "", visible_delete)
        except Exception as exc:
            return (False, no_update, no_update, no_update, no_update, no_update,
                    no_update, no_update, no_update, no_update, no_update, no_update,
                    no_update, dbc.Alert(f"Could not load meal details: {exc}", color="danger"), hidden_delete)

    raise PreventUpdate


@app.callback(
    Output("mp_existing_wrap", "style"),
    Output("mp_new_wrap", "style"),
    Output("mp_plan_category_wrap", "style"),
    Output("mp_new_category_wrap", "style"),
    Input("mp_meal_mode", "value"),
    Input("mp_modal_context", "data"),
)
def toggle_meal_entry(mode, context):
    is_plan = (context or {}).get("mode") == "plan"
    is_plan_edit = is_plan and (context or {}).get("editing")
    is_catalog_edit = (context or {}).get("mode") == "catalog_edit"
    if mode == "new":
        return (
            {"display": "none"}, {"display": "block"},
            {"display": "block" if is_plan and not is_plan_edit else "none"},
            {"display": "block" if (not is_plan) else "none"},
        )
    return (
        {"display": "block"}, {"display": "none"},
        {"display": "block" if is_plan and not is_plan_edit else "none"},
        {"display": "none"},
    )


@app.callback(
    Output("mp_existing_meal", "options", allow_duplicate=True),
    Input("mp_plan_category", "value"),
    State("mp_modal_context", "data"),
    prevent_initial_call=True,
)
def load_category_meals(category, context):
    if (context or {}).get("mode") != "plan" or not category:
        return []
    try:
        meals = _get_active_meals(category)
        return [
            {"label": f"{meal[1]} · {meal[3]:g} kcal", "value": meal[0]}
            for meal in meals
        ]
    except Exception:
        return []


@app.callback(
    Output("mp_new_meal_allergens", "options"),
    Input("mp_meal_modal", "is_open"),
)
def load_allergen_options(is_open):
    if not is_open:
        raise PreventUpdate
    try:
        return [{"label": name, "value": allergen_id} for allergen_id, name in _get_allergens()]
    except Exception:
        return []


@app.callback(
    Output("mp_meal_modal", "is_open", allow_duplicate=True),
    Output("mp_refresh", "data"),
    Output("mp_modal_message", "children", allow_duplicate=True),
    Input("mp_modal_save", "n_clicks"),
    State("mp_modal_context", "data"),
    State("mp_meal_mode", "value"),
    State("mp_existing_meal", "value"),
    State("mp_new_meal_name", "value"),
    State("mp_new_meal_category", "value"),
    State("mp_plan_category", "value"),
    State("mp_new_meal_calories", "value"),
    State("mp_new_meal_allergens", "value"),
    State("mp_refresh", "data"),
    State("currentuserid", "data"),
    prevent_initial_call=True,
)
def save_meal(n_clicks, context, mode, existing_meal, meal_name,
              new_category, plan_category, calories, allergen_ids, refresh, userid):
    if not n_clicks:
        raise PreventUpdate
    user = access.get_user(userid)
    if user is None or user.get("designation") == "teacher":
        return False, no_update, dbc.Alert("You have view-only access to meal plans.", color="warning")
    if not context:
        return True, no_update, dbc.Alert("The meal form context is missing. Close and reopen the form.", color="danger")
    if context.get("mode") == "plan":
        category = context.get("category") if context.get("editing") else plan_category
        if not category:
            return True, no_update, dbc.Alert("Choose a meal category first.", color="warning")
        context = {**context, "category": category}
    else:
        category = new_category
    try:
        if context.get("mode") == "catalog_edit":
            _update_meal(context["meal_id"], meal_name, category, calories, allergen_ids)
        else:
            _save_meal_and_assignment(
                context, mode, existing_meal, meal_name, category, calories, allergen_ids
            )
        return False, (refresh or 0) + 1, ""
    except Exception as exc:
        return True, no_update, dbc.Alert(f"Unable to save meal: {exc}", color="danger")


@app.callback(
    Output("mp_access_notice", "children"),
    Input("currentuserid", "data"),
)
def show_meal_plan_access_notice(userid):
    user = access.get_user(userid)
    if user is not None and user.get("designation") == "teacher":
        return dbc.Alert(
            [
                html.I(className="fas fa-eye me-2"),
                html.Strong("View-only access. "),
                "You do not have editing access to this module. You can view the weekly meal plans and meal catalog, but you cannot add, edit, or delete records.",
            ],
            color="info",
            className="mb-0",
            style={"border": "1px solid #B6DCE8", "borderRadius": "0.6rem"},
        )
    return None


@app.callback(
    Output("mp_catalog_add", "style"),
    Input("currentuserid", "data"),
)
def set_catalog_add_visibility(userid):
    user = access.get_user(userid)
    if user is None or user.get("designation") == "teacher":
        return {"display": "none"}
    return {"display": "inline-block"}


@app.callback(
    Output("mp_catalog_table", "children"),
    Input("mp_meal_search", "value"),
    Input("mp_meal_category_filter", "value"),
    Input("mp_refresh", "data"),
    State("currentuserid", "data"),
)
def render_catalog(search_text, category_filter, refresh, userid):
    try:
        user = access.get_user(userid)
        can_edit = user is not None and user.get("designation") != "teacher"
        meals = _get_active_meals(category_filter)
        needle = (search_text or "").strip().lower()
        if needle:
            meals = [m for m in meals if needle in m[1].lower() or needle in m[4].lower()]
        if not meals:
            return dbc.Alert("No registered meals match your search.", color="light")
        header_card = dbc.Card(
            dbc.CardBody(
                html.Div(
                    [
                        html.Div("Meal"),
                        html.Div("Category"),
                        html.Div("Calories / Serving"),
                        html.Div("Possible Allergens"),
                        html.Div("Action" if can_edit else ""),
                    ],
                    className="mp-catalog-grid mp-catalog-header-grid",
                ),
                className="py-2 px-3",
            ),
            className="mp-catalog-header-card",
        )

        meal_cards = []
        for meal_id, name, category, calories, allergens in meals:
            meal_cards.append(
                dbc.Card(
                    dbc.CardBody(
                        html.Div(
                            [
                                html.Div(name),
                                html.Div(
                                    category,
                                    style={"color": _category_color(category), "fontWeight": "600"},
                                ),
                                html.Div(f"{calories:g} kcal"),
                                html.Div(allergens or "None listed"),
                                html.Div(
                                    [
                                        dbc.Button(
                                            "Edit",
                                            id={"type": "mp_edit_catalog_meal", "meal_id": meal_id},
                                            color="info", outline=True, size="sm", className="me-2",
                                        ),
                                        dbc.Button(
                                            "Delete",
                                            id={"type": "mp_delete_meal", "meal_id": meal_id},
                                            color="danger", outline=False, size="sm",
                                        ),
                                    ] if can_edit else ""
                                ),
                            ],
                            className="mp-catalog-grid mp-catalog-row-grid",
                        ),
                        className="py-1 px-3",
                    ),
                    className="mp-catalog-row-card",
                )
            )

        return html.Div([header_card, *meal_cards], className="w-100")
    except Exception as exc:
        return dbc.Alert(f"Could not load meal catalog: {exc}", color="danger")


@app.callback(
    Output("mp_meal_modal", "is_open", allow_duplicate=True),
    Output("mp_refresh", "data", allow_duplicate=True),
    Output("mp_modal_message", "children", allow_duplicate=True),
    Output("mp_modal_delete", "style", allow_duplicate=True),
    Input("mp_modal_delete", "n_clicks"),
    State("mp_modal_context", "data"),
    State("mp_refresh", "data"),
    State("currentuserid", "data"),
    prevent_initial_call=True,
)
def delete_from_modal(n_clicks, context, refresh, userid):
    if not n_clicks or not context:
        raise PreventUpdate
    user = access.get_user(userid)
    if user is None or user.get("designation") == "teacher":
        return False, no_update, dbc.Alert("You have view-only access to meal plans.", color="warning"), {"display": "none"}
    try:
        if context.get("mode") == "plan" and context.get("editing"):
            _remove_meal_from_plan(context["date"], context["category"])
        elif context.get("mode") == "catalog_edit":
            _delete_meal(context["meal_id"])
        else:
            raise ValueError("There is no saved meal or plan assignment to delete.")
        return False, (refresh or 0) + 1, "", {"display": "none"}
    except Exception as exc:
        return True, no_update, dbc.Alert(f"Unable to delete: {exc}", color="danger"), {"display": "inline-block"}


@app.callback(
    Output("mp_refresh", "data", allow_duplicate=True),
    Input({"type": "mp_delete_meal", "meal_id": ALL}, "n_clicks"),
    State("mp_refresh", "data"),
    State("currentuserid", "data"),
    prevent_initial_call=True,
)
def delete_meal(clicks, refresh, userid):
    triggered = callback_context.triggered_id
    if not isinstance(triggered, dict) or not any(clicks or []):
        raise PreventUpdate
    user = access.get_user(userid)
    if user is None or user.get("designation") == "teacher":
        raise PreventUpdate
    try:
        _delete_meal(triggered["meal_id"])
        return (refresh or 0) + 1
    except Exception:
        raise PreventUpdate
