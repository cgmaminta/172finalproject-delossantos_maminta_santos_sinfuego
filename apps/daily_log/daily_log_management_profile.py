import calendar
import datetime
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import dash_bootstrap_components as dbc
import pandas as pd
from dash import ALL, Input, Output, State, callback_context, dcc, html, no_update
from dash.exceptions import PreventUpdate

from app import app
from apps import dbconnect as db

PATH = '/daily_log/daily_log_management_profile'
LIST_PATH = '/daily_log/daily_log_management'
WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

STATUS_OPTIONS = [
    {'label': 'Present', 'value': 'present'},
    {'label': 'Absent', 'value': 'absent'},
    {'label': 'No record', 'value': 'none'},
]

# Small text under each day number showing who recorded it
RECORDER_STYLE = {
    'fontSize': '0.6rem',
    'lineHeight': '1.1',
    'display': 'block',
    'whiteSpace': 'nowrap',
    'overflow': 'hidden',
    'textOverflow': 'ellipsis',
    'opacity': 0.85,
    'marginTop': '0.1rem',
}


def today_manila():
    return datetime.datetime.now(ZoneInfo('Asia/Manila')).date()


def parse_params(search):
    """Read ?enrolment=<id>&month=<YYYY-MM> from the URL."""
    params = parse_qs(urlparse(search or '').query)
    try:
        enrolment_id = int(params['enrolment'][0])
    except (KeyError, IndexError, ValueError):
        enrolment_id = None

    month_str = params.get('month', [''])[0]
    try:
        year, month = map(int, month_str.split('-'))
        datetime.date(year, month, 1)
    except ValueError:
        month_str = today_manila().strftime('%Y-%m')
    return enrolment_id, month_str


def shift_month(month_str, delta):
    """Move a 'YYYY-MM' string forward or back by delta months."""
    year, month = map(int, month_str.split('-'))
    total = year * 12 + (month - 1) + delta
    return f'{total // 12}-{total % 12 + 1:02d}'


def status_from_bool(value):
    if value is None or pd.isna(value):
        return None
    return 'present' if value else 'absent'


def status_on(enrolment_id, day):
    """Return 'present', 'absent', or None for one student on one date."""
    df = db.getDataFromDB(
        "SELECT attendance_status AS status FROM daily_log "
        "WHERE enrolment_id = %s AND log_date::date = %s",
        [enrolment_id, day],
        ['status'],
    )
    if df.empty:
        return None
    return status_from_bool(df['status'][0])


def month_url(enrolment_id, month_str):
    return f'{PATH}?enrolment={enrolment_id}&month={month_str}'


layout = html.Div(
    [
        dcc.Store(id='pf_refresh', data=0),
        dcc.Store(id='pf_selected_day', data=None),

        dbc.Button('← Back to daily log', href=LIST_PATH,
                   className='btn-outline-custom btn-sm mb-3'),
        html.H2(id='pf_title', className='page-header'),
        html.Div(id='pf_nav', className='d-flex gap-2 mb-3'),
        html.Div(id='pf_summary', className='mb-3'),

        dbc.Card(
            dbc.CardBody(html.Div(id='pf_calendar')),
            className='app-card mb-3',
        ),

        # Hidden until a day is clicked
        html.Div(
            dbc.Card(
                dbc.CardBody(
                    [
                        html.H5(id='pf_edit_label', className='fw-bold'),
                        dbc.Alert(id='pf_alert', is_open=False, dismissable=True),
                        dbc.RadioItems(
                            id='pf_status',
                            options=STATUS_OPTIONS,
                            value=None,
                            inline=True,
                        ),
                        dbc.Button('Save', id='pf_save', color='primary',
                                   className='mt-3', n_clicks=0),
                    ]
                ),
                className='app-card',
            ),
            id='pf_editor',
            className='d-none',
        ),
    ]
)


# =============================================================================
# RENDER: title, navigation, summary, and the month calendar
# =============================================================================

def summary_strip(present, absent, no_record, rate):
    def stat(label, value, color, first=False):
        return html.Div(
            [
                html.Div(str(value), className=f'fs-4 fw-bold text-{color} lh-1'),
                html.Div(label, className='small text-muted text-uppercase mt-1'),
            ],
            className='px-3 text-center' + ('' if first else ' border-start'),
        )

    rate_text = f'{rate:.0f}%' if rate is not None else '—'
    return html.Div(
        [
            stat('Present', present, 'success', first=True),
            stat('Absent', absent, 'danger'),
            stat('No record', no_record, 'secondary'),
            stat('Attendance rate', rate_text, 'primary'),
        ],
        className='d-inline-flex align-items-center bg-white rounded-3 shadow-sm border py-2 px-1',
    )


@app.callback(
    Output('pf_title', 'children'),
    Output('pf_nav', 'children'),
    Output('pf_summary', 'children'),
    Output('pf_calendar', 'children'),
    Input('url', 'pathname'),
    Input('url', 'search'),
    Input('pf_refresh', 'data'),
)
def pf_render(pathname, search, _refresh):
    if pathname != PATH:
        raise PreventUpdate

    enrolment_id, month_str = parse_params(search)
    if not enrolment_id:
        return 'Attendance record', [], '', dbc.Alert(
            'Open a student from the Daily Log list.', color='info')

    year, month = map(int, month_str.split('-'))
    first_day = datetime.date(year, month, 1)
    next_month = datetime.date(year + (month == 12), month % 12 + 1, 1)

    name_df = db.getDataFromDB(
        """
        SELECT s.student_last_name, s.student_first_name
        FROM program_enrolment pe
            JOIN student s ON s.student_lrn = pe.student_lrn
        WHERE pe.enrolment_id = %s
        """,
        [enrolment_id],
        ['last_name', 'first_name'],
    )
    if name_df.empty:
        return 'Student not found', [], '', dbc.Alert(
            'This student could not be found.', color='warning')

    student = f"{name_df['last_name'][0]}, {name_df['first_name'][0]}"

    # Each log for the month, with the name of the teacher who recorded it
    log_df = db.getDataFromDB(
        """
        SELECT dl.log_date,
               dl.attendance_status AS status,
               t.teacher_name AS recorded_by_name
        FROM daily_log dl
            LEFT JOIN users u ON u.user_id = dl.recorded_by
            LEFT JOIN teacher t ON t.employee_id = u.employee_id
        WHERE dl.enrolment_id = %s
          AND dl.log_date >= %s
          AND dl.log_date < %s
        """,
        [enrolment_id, first_day, next_month],
        ['log_date', 'status', 'recorded_by_name'],
    )
    status_by_day = {}
    recorder_by_day = {}
    for _, r in log_df.iterrows():
        day_number = pd.Timestamp(r['log_date']).day
        status = status_from_bool(r['status'])
        if status:
            status_by_day[day_number] = status
            name = r['recorded_by_name']
            recorder_by_day[day_number] = (
                '—' if name is None or pd.isna(name) else name
            )

    today = today_manila()

    # Summary: school days (Mon to Fri) from the 1st up to today
    days_in_month = calendar.monthrange(year, month)[1]
    school_days = [
        d for d in range(1, days_in_month + 1)
        if datetime.date(year, month, d) <= today
        and datetime.date(year, month, d).weekday() < 5
    ]
    present_count = sum(1 for d in school_days if status_by_day.get(d) == 'present')
    absent_count = sum(1 for d in school_days if status_by_day.get(d) == 'absent')
    no_record_count = len(school_days) - present_count - absent_count
    marked = present_count + absent_count
    rate = (present_count / marked * 100) if marked else None
    summary = summary_strip(present_count, absent_count, no_record_count, rate)

    nav = [
        dbc.Button('← Previous month',
                   href=month_url(enrolment_id, shift_month(month_str, -1)),
                   className='btn-outline-custom btn-sm'),
        dbc.Button('Next month →',
                   href=month_url(enrolment_id, shift_month(month_str, 1)),
                   className='btn-outline-custom btn-sm'),
    ]

    header = html.Thead(html.Tr([html.Th(d, className='text-center') for d in WEEKDAYS]))

    body_rows = []
    for week in calendar.monthcalendar(year, month):
        cells = []
        for day in week:
            if day == 0:
                cells.append(html.Td(''))
                continue

            day_date = datetime.date(year, month, day)
            classes = ['dl-day-cell']
            status = status_by_day.get(day)
            if status:
                classes.append(f'dl-{status}')
            if day_date == today:
                classes.append('dl-today')

            content = [
                html.Button(
                    str(day),
                    id={'type': 'pf_day', 'index': day},
                    n_clicks=0,
                    className='dl-day-btn',
                ),
            ]
            if day in recorder_by_day:
                content.append(
                    html.Span(recorder_by_day[day], style=RECORDER_STYLE,
                              title=f'Recorded by {recorder_by_day[day]}')
                )

            cells.append(html.Td(content, className=' '.join(classes)))
        body_rows.append(html.Tr(cells))

    calendar_table = dbc.Table(
        [header, html.Tbody(body_rows)],
        bordered=True,
        className='dl-calendar mb-3',
    )

    legend = html.Div(
        [
            html.Span('Present', className='dl-legend dl-present'),
            html.Span('Absent', className='dl-legend dl-absent'),
            html.Span('No record', className='dl-legend'),
        ],
        className='d-flex gap-2 flex-wrap',
    )

    title = f"{student}: {first_day.strftime('%B %Y')}"
    return title, nav, summary, [calendar_table, legend]


# =============================================================================
# PICK A DAY: load its current status into the editor
# =============================================================================

@app.callback(
    Output('pf_selected_day', 'data'),
    Output('pf_status', 'value'),
    Output('pf_edit_label', 'children'),
    Output('pf_editor', 'className'),
    Input({'type': 'pf_day', 'index': ALL}, 'n_clicks'),
    State('url', 'search'),
    prevent_initial_call=True,
)
def pf_pick_day(clicks, search):
    triggered = callback_context.triggered
    if not triggered or not triggered[0]['value']:
        raise PreventUpdate

    enrolment_id, month_str = parse_params(search)
    if not enrolment_id:
        raise PreventUpdate

    year, month = map(int, month_str.split('-'))
    chosen = datetime.date(year, month, callback_context.triggered_id['index'])

    current = status_on(enrolment_id, chosen)
    label = f"Edit {chosen.strftime('%A, %B %d, %Y')}"
    return chosen.isoformat(), current or 'none', label, ''


# =============================================================================
# SAVE: insert, update, or delete the record for the selected day
# =============================================================================

@app.callback(
    Output('pf_alert', 'children'),
    Output('pf_alert', 'color'),
    Output('pf_alert', 'is_open'),
    Output('pf_refresh', 'data'),
    Input('pf_save', 'n_clicks'),
    State('pf_status', 'value'),
    State('pf_selected_day', 'data'),
    State('url', 'search'),
    State('pf_refresh', 'data'),
    State('currentuserid', 'data'),
    prevent_initial_call=True,
)
def pf_save(n_clicks, choice, selected_day, search, refresh, userid):
    enrolment_id, _ = parse_params(search)
    if not enrolment_id or not selected_day:
        return 'Pick a day on the calendar first.', 'warning', True, no_update
    if not choice:
        return 'Choose Present, Absent, or No record.', 'warning', True, no_update
    if not userid or userid < 0:
        return 'Your session has expired. Please log in again.', 'danger', True, no_update

    day = datetime.date.fromisoformat(selected_day)
    if day > today_manila():
        return 'Attendance cannot be edited for a future date.', 'warning', True, no_update

    current = status_on(enrolment_id, day)

    if choice == 'none':
        if current is None:
            return 'There is no record for this day.', 'info', True, no_update
        db.modifyDB(
            "DELETE FROM daily_log WHERE enrolment_id = %s AND log_date::date = %s",
            [enrolment_id, day],
        )
        message, color = 'Record removed.', 'success'
    else:
        is_present = choice == 'present'
        if current is None:
            db.modifyDB(
                """
                INSERT INTO daily_log (log_date, attendance_status, enrolment_id, recorded_by)
                VALUES (%s, %s, %s, %s)
                """,
                [day, is_present, enrolment_id, userid],
            )
        else:
            db.modifyDB(
                """
                UPDATE daily_log
                SET attendance_status = %s,
                    recorded_by = %s
                WHERE enrolment_id = %s AND log_date::date = %s
                """,
                [is_present, userid, enrolment_id, day],
            )
        message = 'Saved as present.' if is_present else 'Saved as absent.'
        color = 'success'

    return message, color, True, (refresh or 0) + 1