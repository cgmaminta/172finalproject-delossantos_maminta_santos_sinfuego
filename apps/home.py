import datetime
from zoneinfo import ZoneInfo

import dash_bootstrap_components as dbc
from dash import Input, Output, html
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db
from apps.access import ACCESS, get_user, scope_employee_id
from apps.academic_year import get_current_school_year

HIGH_RISK_Z = -1.6448536269514722  # 5th percentile, same as daily log


# =============================================================================
# HERO BUTTONS: each button only shows if the user's designation can open it.
# =============================================================================

HERO_BUTTONS = [
    ('daily_log', 'Open Daily Log', '/daily_log/daily_log_management'),
    ('reports', 'View Reports', '/reports/report'),
]

# Bootstrap Icons shown beside each menu category
CATEGORY_ICONS = {
    'Vegetables': 'bi-leaf-fill',
    'Meat & Protein': 'bi-egg-fried',
    'Soup': 'bi-cup-hot-fill',
    'Fruits / Dessert': 'bi-apple',
}


# =============================================================================
# HELPERS
# =============================================================================

def now_manila():
    return datetime.datetime.now(ZoneInfo('Asia/Manila'))


def stat_card(label, value, css_class):
    return dbc.Col(
        html.Div(
            [
                html.Span(label, className='home-stat-label'),
                html.Span(str(value), className='home-stat-value'),
            ],
            className=f'home-card home-stat-card {css_class}',
        ),
        xs=12, md=4,
    )


def attendance_stats(user, day):
    """Present, absent, and not-recorded counts for high-risk students this user can see."""
    scope = scope_employee_id(user)

    df = db.getDataFromDB(
        """
        SELECT COUNT(*) AS enrolled,
               COUNT(*) FILTER (WHERE dl.attendance_status = TRUE)  AS present,
               COUNT(*) FILTER (WHERE dl.attendance_status = FALSE) AS absent
        FROM program_enrolment pe
            JOIN student s ON s.student_lrn = pe.student_lrn
            JOIN student_class sc ON sc.class_id = pe.class_id
                  AND sc.school_year = %s
                  AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
            JOIN LATERAL (
                SELECT h.z_score
                FROM health_record h
                WHERE h.student_lrn = pe.student_lrn
                ORDER BY h.record_date DESC NULLS LAST, h.record_id DESC
                LIMIT 1
            ) hr ON hr.z_score < %s
            LEFT JOIN daily_log dl
                   ON dl.enrolment_id = pe.enrolment_id
                  AND dl.log_date::date = %s
        WHERE COALESCE(pe.enrolment_status, TRUE) = TRUE
          AND COALESCE(s.student_delete_ind, FALSE) = FALSE
          AND (%s IS NULL OR sc.employee_id = %s)
        """,
        [get_current_school_year(), HIGH_RISK_Z, day, scope, scope],
        ['enrolled', 'present', 'absent'],
    )

    if df is None or df.empty:
        return 0, 0, 0

    enrolled = int(df['enrolled'][0])
    present = int(df['present'][0])
    absent = int(df['absent'][0])
    not_recorded = enrolled - present - absent
    return present, absent, not_recorded


def todays_dishes(day):
    """Active dish names and calories for the day's plan, as (category, name, calories)."""
    df = db.getDataFromDB(
        """
        SELECT mpd.meal_category, m.meal_name, m.calories
        FROM meal_plan mp
            JOIN meal_plan_details mpd ON mpd.plan_id = mp.plan_id
            JOIN meal m ON m.meal_id = mpd.meal_id
        WHERE mp.plan_delete_ind = FALSE
          AND m.meal_active = TRUE
          AND mp.effective_date::date = %s
        ORDER BY CASE mpd.meal_category
                    WHEN 'Vegetables' THEN 1
                    WHEN 'Meat & Protein' THEN 2
                    WHEN 'Soup' THEN 3
                    WHEN 'Fruits / Dessert' THEN 4
                 END
        """,
        [day],
        ['category', 'meal_name', 'calories'],
    )
    if df is None or df.empty:
        return []
    return [(r['category'], r['meal_name'], r['calories']) for _, r in df.iterrows()]


def dishes_col(dishes):
    if not dishes:
        body = html.Div('No meal plan for today.', className='home-dish-empty')
    else:
        body = html.Ul(
            [
                html.Li(
                    [
                        html.Span(
                            html.I(className=f"bi {CATEGORY_ICONS.get(category, 'bi-circle')}"),
                            className='home-dish-icon',
                        ),
                        html.Div(
                            [
                                html.Span(category, className='home-dish-category'),
                                html.Span(name, className='home-dish-name'),
                            ],
                            className='home-dish-text',
                        ),
                        html.Span(f"{float(calories):g} kcal", className='home-dish-kcal'),
                    ],
                    className='home-dish-item',
                )
                for category, name, calories in dishes
            ],
            className='home-dish-list list-unstyled mb-0',
        )

    return dbc.Col(
        html.Div(
            [
                html.Div(
                    [
                        html.Span("Today's menu", className='home-menu-title'),
                        html.Span(f"{len(dishes)} dishes", className='home-menu-count'),
                    ],
                    className='home-menu-header',
                ),
                body,
            ],
            className='home-card home-menu-card',
        ),
        xs=12,
    )


# =============================================================================
# LAYOUT
# =============================================================================

layout = html.Div(
    [
        html.Div(
            "Feeding Program Database Management System",
            className="page-header",
        ),

        # Hero: text on the left, photo on the right, on a frosted panel
        html.Div(
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.H1(
                                'Welcome!',
                                id='home_title',
                                className='hero-title',
                            ),
                            html.P(
                                'Track attendance, plan meals, and keep every student fed. '
                                'This app brings daily logs, enrolments, class profiles, '
                                'and meal plans into one place.',
                                className='hero-intro',
                            ),
                            html.Div(id='home_actions', className='mt-4'),
                        ],
                        xs=12, lg=6,
                        className='d-flex flex-column justify-content-center p-4 p-lg-5',
                    ),
                    dbc.Col(
                        html.Img(
                            src='/assets/Feeding.webp',
                            className='hero-image',
                            alt='Students eating a meal together',
                        ),
                        xs=12, lg=6,
                        className='p-3 p-lg-4 d-flex align-items-center',
                    ),
                ],
                className='g-0 align-items-center',
            ),
            className='home-hero',
        ),

        # Today at a glance: filled in by the callback based on the user's role
        html.Div(id='home_stats', className='mt-4'),

        # Footer
        html.Div(
            [
                html.Hr(),
                html.P(
                    'Need help? Contact the app owner.',
                    className='fst-italic mb-0',
                    style={'opacity': 0.7},
                ),
            ],
            className='mt-4 pt-2',
        ),
    ],
    className='px-4 pb-4',
)


# =============================================================================
# CALLBACK: greeting, hero buttons, and today's stats for this user
# =============================================================================

@app.callback(
    Output('home_title', 'children'),
    Output('home_actions', 'children'),
    Output('home_stats', 'children'),
    Input('url', 'pathname'),
    Input('currentuserid', 'data'),
)
def home_content(pathname, userid):
    if pathname not in ('/', '/home'):
        raise PreventUpdate

    user = get_user(userid)

    if user:
        title = ['Welcome, ', html.Span(user['username'], className='hero-accent'), '!']
        granted = ACCESS.get(user['designation'], [])
    else:
        title = 'Welcome!'
        granted = []

    # Hero buttons
    buttons = []
    for key, label, href in HERO_BUTTONS:
        if key not in granted:
            continue
        buttons.append(
            dbc.Button(label, href=href, color='primary', className='me-2 mb-2')
        )
    actions = html.Div(buttons) if buttons else ''

    # Today at a glance
    stats = ''
    if user:
        now = now_manila()
        today = now.date()
        blocks = []

        if 'daily_log' in granted:
            present, absent, not_recorded = attendance_stats(user, today)
            blocks.append(
                dbc.Row(
                    [
                        stat_card('Present', present, 'home-stat-present'),
                        stat_card('Absent', absent, 'home-stat-absent'),
                        stat_card('Not recorded', not_recorded, 'home-stat-unrecorded'),
                    ],
                    className='g-3',
                )
            )

        if 'meal_plans' in granted:
            blocks.append(
                dbc.Row([dishes_col(todays_dishes(today))], className='g-3 mt-1')
            )

        if blocks:
            stats = html.Div(
                [
                    html.H5(
                        f"Today at a glance · {now:%B %d, %Y} · {now:%I:%M %p}",
                        className='home-stats-title',
                    ),
                    *blocks,
                ]
            )

    return title, actions, stats