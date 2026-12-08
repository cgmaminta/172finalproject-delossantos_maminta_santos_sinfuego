import datetime
from zoneinfo import ZoneInfo

import dash_bootstrap_components as dbc
import pandas as pd
from dash import ALL, Input, Output, State, callback_context, dcc, html, no_update
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db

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

        html.H2('Daily Log', className='page-header'),

        dbc.Row(
            [
                dbc.Col(
                    [
                        dbc.Label('Date', html_for='dl_date', className='login-label'),
                        dcc.DatePickerSingle(
                            id='dl_date',
                            date=today_manila().isoformat(),
                            max_date_allowed=today_manila(),
                            month_format='MMM Do, YY',
                        ),
                    ],
                    md=4,
                ),
                dbc.Col(
                    html.Div(id='dl_summary'),
                    md=8,
                    className='d-flex justify-content-md-end align-items-end mt-3 mt-md-0',
                ),
            ],
            className='mb-3 align-items-end',
        ),

        dbc.Alert(id='dl_alert', is_open=False, dismissable=True),

        html.Div(id='dl_meals'),

        dbc.Card(
            dbc.CardBody(html.Div(id='dl_list')),
            className='app-card',
        ),
    ]
)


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

    cols = []
    for _, r in df.iterrows():
        color, icon = CATEGORY_STYLE.get(r['category'], ('secondary', 'bi bi-circle'))
        cols.append(
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.Div(
                            [
                                html.I(className=f'{icon} me-2'),
                                html.Span(r['category'], className='small text-uppercase fw-semibold'),
                            ],
                            className=f'text-{color} mb-2',
                        ),
                        html.Div(r['meal_name'], className='fs-5 fw-semibold mb-1'),
                        html.Div(f"{float(r['calories']):.0f} kcal", className='text-muted small'),
                    ]),
                    className='h-100 border-0 shadow-sm',
                    style={'borderTop': f'4px solid var(--bs-{color})'},
                ),
                xs=12, sm=6, lg=3,
                className='mb-3',
            )
        )

    return html.Div([
        html.H5('Meals for this date', className='mb-3'),
        dbc.Row(cols, className='g-3'),
    ], className='mb-3')


# =============================================================================
# SUMMARY: present / absent / not recorded counts for the selected date
# =============================================================================

@app.callback(
    Output('dl_summary', 'children'),
    Input('dl_date', 'date'),
    Input('dl_refresh', 'data'),
    Input('url', 'pathname'),
)
def dl_load_summary(log_date, _refresh, pathname):
    if pathname != PATH or not log_date:
        raise PreventUpdate

    log_day = datetime.date.fromisoformat(log_date)

    sql = """
        SELECT COUNT(*) AS enrolled,
               COUNT(*) FILTER (WHERE dl.attendance_status = TRUE)  AS present,
               COUNT(*) FILTER (WHERE dl.attendance_status = FALSE) AS absent
        FROM program_enrolment pe
            JOIN student s ON s.student_lrn = pe.student_lrn
            LEFT JOIN daily_log dl
                   ON dl.enrolment_id = pe.enrolment_id
                  AND dl.log_date::date = %s
        WHERE COALESCE(pe.enrolment_status, TRUE) = TRUE
          AND COALESCE(s.student_delete_ind, FALSE) = FALSE
    """
    df = db.getDataFromDB(sql, [log_day], ['enrolled', 'present', 'absent'])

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
)
def dl_load_list(log_date, _refresh, pathname):
    if pathname != PATH or not log_date:
        raise PreventUpdate

    log_day = datetime.date.fromisoformat(log_date)

    sql = """
        SELECT pe.enrolment_id,
               s.student_lrn,
               s.student_last_name,
               pe.grade_level,
               pe.student_section,
               dl.attendance_status AS status
        FROM program_enrolment pe
            JOIN student s ON s.student_lrn = pe.student_lrn
            LEFT JOIN daily_log dl
                   ON dl.enrolment_id = pe.enrolment_id
                  AND dl.log_date::date = %s
        WHERE COALESCE(pe.enrolment_status, TRUE) = TRUE
          AND COALESCE(s.student_delete_ind, FALSE) = FALSE
        ORDER BY pe.grade_level, pe.student_section, LOWER(s.student_last_name)
    """
    df = db.getDataFromDB(
        sql,
        [log_day],
        ['enrolment_id', 'lrn', 'last_name', 'grade', 'section', 'status'],
    )

    if df is None or df.empty:
        return dbc.Alert('No enrolled students yet.', color='info', className='m-0')

    rows = []
    for _, r in df.iterrows():
        enrolment_id = int(r['enrolment_id'])
        status = status_from_bool(r['status'])

        if status:
            status_cell = dbc.Badge(STATUS_LABEL[status], color=STATUS_COLOR[status])
        else:
            status_cell = html.Span('Not recorded', className='text-muted')

        rows.append(
            html.Tr(
                [
                    html.Td(str(r['lrn'])),
                    html.Td(r['last_name'], className='fw-semibold'),
                    html.Td(f"Grade {r['grade']} - {r['section']}"),
                    html.Td(status_cell),
                    html.Td(
                        [
                            dbc.Button(
                                'Record attendance',
                                id={'type': 'dl_record', 'index': enrolment_id},
                                color='primary',
                                size='sm',
                                className='me-2 mb-1',
                                disabled=status is not None,
                                n_clicks=0,
                            ),
                            dbc.Button(
                                'Mark absent',
                                id={'type': 'dl_absent', 'index': enrolment_id},
                                color='danger',
                                outline=True,
                                size='sm',
                                className='mb-1',
                                disabled=status is not None,
                                n_clicks=0,
                            ),
                        ]
                    ),
                    html.Td(
                        dbc.Button(
                            'See attendance record',
                            href=f"{PROFILE_PATH}?enrolment={enrolment_id}&month={log_day:%Y-%m}",
                            className='btn-outline-custom btn-sm',
                        )
                    ),
                ]
            )
        )

    header = html.Thead(
        html.Tr([html.Th(h) for h in [
            'LRN', 'Last Name', 'Grade & Section', 'Status', '', '',
        ]])
    )
    return dbc.Table(
        [header, html.Tbody(rows)],
        hover=True,
        responsive=True,
        className='align-middle mb-0',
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

    exists = db.getDataFromDB(
        "SELECT log_id FROM daily_log WHERE enrolment_id = %s AND log_date::date = %s",
        [enrolment_id, log_day],
        ['log_id'],
    )
    if not exists.empty:
        return 'Attendance is already recorded for this student on this date.', 'warning', True, no_update

    db.modifyDB(
        """
        INSERT INTO daily_log (log_date, attendance_status, enrolment_id)
        VALUES (%s, %s, %s)
        """,
        [log_day, is_present, enrolment_id],
    )

    if is_present:
        message, color = 'Attendance recorded as present.', 'success'
    else:
        message, color = 'Student marked as absent.', 'warning'

    return message, color, True, (refresh or 0) + 1