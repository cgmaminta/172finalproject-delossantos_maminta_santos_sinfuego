import datetime
from zoneinfo import ZoneInfo

import dash_bootstrap_components as dbc
import pandas as pd
from dash import ALL, Input, Output, State, callback_context, dcc, html, no_update
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db
from apps import access
from apps.school_health_records.student_health_records import classify_percentile, numeric
from apps.academic_year import (
    QUARTERS,
    default_quarter,
    ensure_quarter_cycles,
    fmt_period,
    get_current_school_year,
    get_quarter_periods,
    get_school_year_options,
    get_year_range,
    is_year_ended,
    quarter_option_label,
)

PATH = '/daily_log/daily_log_management'
PROFILE_PATH = '/daily_log/daily_log_management_profile'

STATUS_LABEL = {'present': 'Present', 'absent': 'Absent'}
STATUS_COLOR = {'present': 'success', 'absent': 'danger'}

CATEGORY_STYLE = {
    'Vegetables': ('success', 'bi bi-flower1'),
    'Meat & Protein': ('danger', 'bi bi-egg-fried'),
    'Soup': ('warning', 'bi bi-cup-hot'),
    'Fruits / Dessert': ('info', 'bi bi-apple'),
}


def today_manila():
    return datetime.datetime.now(ZoneInfo('Asia/Manila')).date()


def status_from_bool(value):
    """attendance_status is a boolean: True = present, False = absent, None = no record."""
    if value is None or pd.isna(value):
        return None
    return 'present' if value else 'absent'


layout = html.Div(
    [
        dcc.Store(id='dl_refresh', data=0),

        html.H2('Daily Log', className="fw-bold text-primary"),

        dbc.Row(
            [
                dbc.Col(
                    [
                        dbc.Label('Academic Year', className='login-label'),
                        dbc.Select(id='dl_year', options=[], value=None),
                    ],
                    xs=6, lg=2,
                ),
                dbc.Col(
                    [
                        dbc.Label('Quarter', className='login-label'),
                        dbc.Select(id='dl_quarter', options=[], value=None),
                    ],
                    xs=6, lg=2,
                ),
                dbc.Col(
                    [
                        dbc.Label('Date', html_for='dl_date', className='login-label d-block'),
                        dcc.DatePickerSingle(
                            id='dl_date',
                            date=None,
                            month_format='MMM Do, YY',
                        ),
                    ],
                    xs=12, lg=3,
                ),
                dbc.Col(
                    html.Div(id='dl_summary'),
                    xs=12, lg=5,
                    className='d-flex justify-content-lg-end align-items-end',
                ),
            ],
            className='mb-2 g-3 align-items-end',
        ),

        html.Div(id='dl_quarter_hint', className='text-muted small mb-3'),

        dbc.Alert(id='dl_alert', is_open=False, dismissable=True),

        html.Div(id='dl_meals'),

        dbc.Card(
            dbc.CardBody(html.Div(id='dl_list')),
            className='app-card',
        ),
    ]
)


# =============================================================================
# FILTERS: academic year -> quarter -> date range
# A quarter is just a date range set in Class Profiles > Quarter Dates.
# =============================================================================

@app.callback(
    Output('dl_year', 'options'),
    Output('dl_year', 'value'),
    Input('url', 'pathname'),
    State('dl_year', 'value'),
)
def dl_load_years(pathname, current):
    if pathname != PATH:
        raise PreventUpdate
    options = get_school_year_options()
    valid = [o['value'] for o in options]
    return options, current if current in valid else get_current_school_year()


@app.callback(
    Output('dl_quarter', 'options'),
    Output('dl_quarter', 'value'),
    Input('dl_year', 'value'),
    State('url', 'pathname'),
)
def dl_load_quarters(year, pathname):
    if pathname != PATH or not year:
        raise PreventUpdate
    ensure_quarter_cycles(year)
    periods = get_quarter_periods(year)
    options = [{'label': quarter_option_label(q, periods[q]), 'value': q} for q in QUARTERS]
    return options, default_quarter(periods)


@app.callback(
    Output('dl_date', 'date'),
    Output('dl_date', 'min_date_allowed'),
    Output('dl_date', 'max_date_allowed'),
    Output('dl_date', 'initial_visible_month'),
    Output('dl_quarter_hint', 'children'),
    Input('dl_year', 'value'),
    Input('dl_quarter', 'value'),
    State('url', 'pathname'),
)
def dl_set_date_range(year, quarter, pathname):
    """The calendar only offers dates inside the chosen quarter."""
    if pathname != PATH or not year or quarter not in QUARTERS:
        raise PreventUpdate

    start, end = get_quarter_periods(year)[quarter]
    if start is None or end is None:
        start, end = get_year_range(year)
        hint = (f'Dates for {quarter} have not been set, so the whole school year is '
                'available. Set them in Class Profiles > Quarter Dates.')
    else:
        hint = f'{quarter}: {fmt_period((start, end))}'

    today = today_manila()
    latest = min(end, today) if start <= today else end
    chosen = min(max(today, start), latest)
    return (chosen.isoformat(), start.isoformat(), latest.isoformat(),
            chosen.isoformat(), hint)


# =============================================================================
# MEALS: the meal plan for the selected date
# =============================================================================

@app.callback(
    Output('dl_meals', 'children'),
    Input('dl_date', 'date'),
    Input('url', 'pathname'),
)
def dl_load_meals(log_date, pathname):
    if pathname != PATH or not log_date:
        raise PreventUpdate

    log_day = datetime.date.fromisoformat(log_date)

    sql = """
        SELECT mpd.meal_category, m.meal_name, m.calories
        FROM meal_plan mp
            JOIN meal_plan_details mpd ON mpd.plan_id = mp.plan_id
            JOIN meal m ON m.meal_id = mpd.meal_id
        WHERE mp.plan_delete_ind = FALSE
          AND mp.effective_date::date = %s
        ORDER BY CASE mpd.meal_category
                    WHEN 'Vegetables' THEN 1
                    WHEN 'Meat & Protein' THEN 2
                    WHEN 'Soup' THEN 3
                    WHEN 'Fruits / Dessert' THEN 4
                 END
    """
    df = db.getDataFromDB(
        sql,
        [log_day],
        ['category', 'meal_name', 'calories'],
    )

    if df is None or df.empty:
        return dbc.Alert('No meal plan for this date.', color='info', className='mb-3')

    chips = []
    for _, r in df.iterrows():
        color, icon = CATEGORY_STYLE.get(r['category'], ('secondary', 'bi bi-circle'))
        chips.append(
            html.Div(
                [
                    html.I(className=f'{icon} me-2 text-{color}'),
                    html.Span(r['category'], className='small text-muted me-2'),
                    html.Span(r['meal_name'], className='fw-semibold'),
                    html.Span(f"{float(r['calories']):.0f} kcal", className='text-muted small ms-2'),
                ],
                className='bg-white border rounded-pill px-3 py-1 text-nowrap',
            )
        )

    return html.Div(
        [html.Span('Meals:', className='fw-semibold me-1'), *chips],
        className='d-flex flex-wrap align-items-center gap-2 mb-3',
    )


# =============================================================================
# SUMMARY: present / absent / not recorded counts for the selected date
# =============================================================================

@app.callback(
    Output('dl_summary', 'children'),
    Input('dl_date', 'date'),
    Input('dl_refresh', 'data'),
    Input('url', 'pathname'),
    Input('dl_year', 'value'),
    State('currentuserid', 'data'),
)
def dl_load_summary(log_date, _refresh, pathname, year, userid):
    if pathname != PATH or not log_date or not year:
        raise PreventUpdate

    log_day = datetime.date.fromisoformat(log_date)
    user = access.get_user(userid)
    employee_id = access.scope_employee_id(user)

    sql = """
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
            ) hr ON hr.z_score < -1.6448536269514722
            LEFT JOIN daily_log dl
                   ON dl.enrolment_id = pe.enrolment_id
                  AND dl.log_date::date = %s
        WHERE COALESCE(pe.enrolment_status, TRUE) = TRUE
          AND COALESCE(s.student_delete_ind, FALSE) = FALSE
          AND (%s IS NULL OR sc.employee_id = %s)
    """
    df = db.getDataFromDB(sql, [year, log_day, employee_id, employee_id], ['enrolled', 'present', 'absent'])

    if df is None or df.empty:
        return ''

    enrolled = int(df['enrolled'][0])
    present = int(df['present'][0])
    absent = int(df['absent'][0])
    not_recorded = enrolled - present - absent

    def stat(label, value, color, first=False):
        return html.Div(
            [
                html.Div(str(value), className=f'fs-4 fw-bold text-{color} lh-1'),
                html.Div(label, className='small text-muted text-uppercase mt-1'),
            ],
            className='px-3 text-center' + ('' if first else ' border-start'),
        )

    return html.Div(
        [
            stat('Present', present, 'success', first=True),
            stat('Absent', absent, 'danger'),
            stat('Not recorded', not_recorded, 'secondary'),
            stat('Enrolled', enrolled, 'primary'),
        ],
        className='d-inline-flex align-items-center bg-white rounded-3 shadow-sm border py-2 px-1',
    )


# =============================================================================
# LIST: all enrolled students with the status for the selected date
# =============================================================================

@app.callback(
    Output('dl_list', 'children'),
    Input('dl_date', 'date'),
    Input('dl_refresh', 'data'),
    Input('url', 'pathname'),
    Input('dl_year', 'value'),
    State('currentuserid', 'data'),
)
def dl_load_list(log_date, _refresh, pathname, year, userid):
    if pathname != PATH or not log_date or not year:
        raise PreventUpdate

    log_day = datetime.date.fromisoformat(log_date)
    user = access.get_user(userid)
    employee_id = access.scope_employee_id(user)

    sql = """
        SELECT pe.enrolment_id,
               s.student_lrn,
               s.student_last_name,
               sc.grade_level AS grade,
               sc.student_section AS section,
               dl.attendance_status AS status,
               rt.teacher_name AS recorded_by_name,
               lr.dietary_restrictions AS dietary,
               lr.allergy AS allergy,
               lr.z_score
        FROM program_enrolment pe
            JOIN student s ON s.student_lrn = pe.student_lrn
            JOIN student_class sc ON sc.class_id = pe.class_id
                  AND sc.school_year = %s
                  AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
            LEFT JOIN daily_log dl
                   ON dl.enrolment_id = pe.enrolment_id
                  AND dl.log_date::date = %s
            LEFT JOIN users ru ON ru.user_id = dl.recorded_by
            LEFT JOIN teacher rt ON rt.employee_id = ru.employee_id
            LEFT JOIN LATERAL (
                SELECT h.z_score, h.dietary_restrictions, h.allergy
                FROM health_record h
                WHERE h.student_lrn = pe.student_lrn
                ORDER BY h.record_date DESC NULLS LAST, h.record_id DESC
                LIMIT 1
            ) lr ON TRUE
        WHERE COALESCE(pe.enrolment_status, TRUE) = TRUE
          AND COALESCE(s.student_delete_ind, FALSE) = FALSE
          AND (%s IS NULL OR sc.employee_id = %s)
        ORDER BY sc.grade_level, sc.student_section, LOWER(s.student_last_name)
    """
    df = db.getDataFromDB(
        sql,
        [year, log_day, employee_id, employee_id],
        ['enrolment_id', 'lrn', 'last_name', 'grade', 'section', 'status',
         'recorded_by_name', 'dietary', 'allergy', 'z_score'],
    )

    if df is None or df.empty:
        return dbc.Alert('No enrolled students for this academic year.', color='info', className='m-0')

    df = df[df['z_score'].map(lambda z: classify_percentile(numeric(z))[1] == 'High')]
    if df.empty:
        return dbc.Alert('No high-risk students are enrolled for this academic year.', color='info', className='m-0')

    locked = is_year_ended(year)
    small = {'padding': '0.1rem 0.5rem', 'fontSize': '0.8rem', 'lineHeight': '1.4'}
    cell = {'padding': '0.25rem 0.5rem'}

    def text_or_dash(value):
        if value is None or pd.isna(value) or not str(value).strip():
            return '—'
        return str(value).strip()

    rows = []
    for _, r in df.iterrows():
        enrolment_id = int(r['enrolment_id'])
        status = status_from_bool(r['status'])
        recorder = text_or_dash(r['recorded_by_name'])
        dietary = text_or_dash(r['dietary'])
        allergy = text_or_dash(r['allergy'])

        if status:
            status_cell = dbc.Badge(STATUS_LABEL[status], color=STATUS_COLOR[status])
        else:
            status_cell = html.Span('Not recorded', className='text-muted')

        # Allergies are a safety item, so a recorded allergy is shown as a red badge
        allergy_cell = (dbc.Badge(allergy, color='danger') if allergy != '—'
                        else html.Span('—', className='text-muted'))

        rows.append(
            html.Tr(
                [
                    html.Td(str(r['lrn']), style=cell),
                    html.Td(r['last_name'], className='fw-semibold', style=cell),
                    html.Td(f"Grade {int(r['grade'])} - {r['section']}", style=cell),
                    html.Td(status_cell, style=cell),
                    html.Td(
                        [
                            dbc.Button(
                                'Present',
                                id={'type': 'dl_record', 'index': enrolment_id},
                                color='success',
                                outline=True,
                                className='me-1',
                                style=small,
                                disabled=status is not None or locked,
                                n_clicks=0,
                            ),
                            dbc.Button(
                                'Absent',
                                id={'type': 'dl_absent', 'index': enrolment_id},
                                color='danger',
                                outline=True,
                                style=small,
                                disabled=status is not None or locked,
                                n_clicks=0,
                            ),
                        ],
                        className='text-nowrap',
                        style=cell,
                    ),
                    html.Td(recorder, style=cell),
                    html.Td(dietary, style=cell),
                    html.Td(allergy_cell, style=cell),
                    html.Td(
                        dbc.Button(
                            'Check record',
                            href=f"{PROFILE_PATH}?enrolment={enrolment_id}&month={log_day:%Y-%m}",
                            color='secondary',
                            outline=True,
                            style=small,
                        ),
                        className='text-end',
                        style=cell,
                    ),
                ]
            )
        )

    sticky = {'position': 'sticky', 'top': 0, 'zIndex': 1, 'background': 'white',
              'padding': '0.4rem 0.5rem', 'boxShadow': 'inset 0 -1px 0 #dee2e6'}
    header = html.Thead(
        html.Tr([html.Th(h, style=sticky) for h in [
            'LRN', 'Last Name', 'Grade & Section', 'Status', 'Attendance',
            'Recorded By', 'Dietary Restrictions', 'Allergy', '',
        ]])
    )
    # The list scrolls inside its own box so the header and filters stay in view.
    return html.Div(
        dbc.Table(
            [header, html.Tbody(rows)],
            hover=True,
            size='sm',
            className='align-middle mb-0',
        ),
        style={'maxHeight': 'calc(100vh - 360px)', 'minHeight': '240px', 'overflow': 'auto'},
    )


# =============================================================================
# RECORD ATTENDANCE (present or absent for the selected date)
# =============================================================================

@app.callback(
    Output('dl_alert', 'children'),
    Output('dl_alert', 'color'),
    Output('dl_alert', 'is_open'),
    Output('dl_refresh', 'data'),
    Input({'type': 'dl_record', 'index': ALL}, 'n_clicks'),
    Input({'type': 'dl_absent', 'index': ALL}, 'n_clicks'),
    State('dl_date', 'date'),
    State('currentuserid', 'data'),
    State('dl_refresh', 'data'),
    prevent_initial_call=True,
)
def dl_record_attendance(present_clicks, absent_clicks, log_date, userid, refresh):
    triggered = callback_context.triggered
    # Ignore buttons that were just rendered with n_clicks = 0
    if not triggered or not triggered[0]['value']:
        raise PreventUpdate

    trigger = callback_context.triggered_id
    enrolment_id = trigger['index']
    is_present = trigger['type'] == 'dl_record'

    if not userid or userid < 0:
        return 'Your session has expired. Please log in again.', 'danger', True, no_update

    log_day = datetime.date.fromisoformat(log_date)
    if log_day > today_manila():
        return 'Attendance cannot be recorded for a future date.', 'warning', True, no_update

    year_df = db.getDataFromDB(
        "SELECT sc.school_year FROM program_enrolment pe "
        "JOIN student_class sc ON sc.class_id = pe.class_id WHERE pe.enrolment_id = %s",
        [enrolment_id], ['school_year'],
    )
    if year_df is not None and not year_df.empty and is_year_ended(str(year_df['school_year'][0])):
        return 'This academic year has ended; attendance can no longer be recorded.', 'warning', True, no_update

    exists = db.getDataFromDB(
        "SELECT log_id FROM daily_log WHERE enrolment_id = %s AND log_date::date = %s",
        [enrolment_id, log_day],
        ['log_id'],
    )
    if not exists.empty:
        return 'Attendance is already recorded for this student on this date.', 'warning', True, no_update

    db.modifyDB(
        """
        INSERT INTO daily_log (log_date, attendance_status, enrolment_id, recorded_by)
        VALUES (%s, %s, %s, %s)
        """,
        [log_day, is_present, enrolment_id, userid],
    )

    if is_present:
        message, color = 'Attendance recorded as present.', 'success'
    else:
        message, color = 'Student marked as absent.', 'warning'

    return message, color, True, (refresh or 0) + 1