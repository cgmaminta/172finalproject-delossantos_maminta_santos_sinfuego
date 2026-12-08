import hashlib


import dash_bootstrap_components as dbc
from dash import dcc, html, callback_context, no_update
from dash.dependencies import Input, Output, State
from dash.exceptions import PreventUpdate


from app import app
from apps import dbconnect as db


layout = html.Div(
    dbc.Card(
        dbc.CardBody([
            html.H2('Welcome back!', className='login-title'),
            html.P('Log in to your account', className='login-subtitle'),

            dbc.Alert(
                'Incorrect username or password. Please check and try again.',
                color='danger',
                id='login_alert',
                is_open=False,
                className='login-alert',
            ),

            dbc.Label('Username', html_for='login_username', className='login-label'),
            dbc.Input(
                type='text',
                id='login_username',
                placeholder='Enter username',
                className='mb-3',
            ),

            dbc.Label('Password', html_for='login_password', className='login-label'),
            dbc.InputGroup(
                [
                    dbc.Input(
                        type='password',
                        id='login_password',
                        placeholder='Enter password',
                    ),
                    dbc.Button(
                        html.I(id='login_toggle_icon', className='bi bi-eye'),
                        id='login_toggle_pw',
                        color='light',
                        n_clicks=0,
                        className='login-eye',
                    ),
                ],
                className='mb-4',
            ),

            dbc.Button('Log in', id='login_loginbtn', color='primary', className='w-100 mb-3'),

            html.Div(
                [
                    html.Hr(className='login-rule'),
                    html.Span('New user?', className='login-divider-text'),
                    html.Hr(className='login-rule'),
                ],
                className='login-divider',
            ),

            dbc.Button('Sign up', href='/signup', className='btn-outline-custom w-100'),
        ]),
        className='login-card',
    ),
    className='login-wrap',
)


@app.callback(
    Output('login_password', 'type'),
    Output('login_toggle_icon', 'className'),
    Input('login_toggle_pw', 'n_clicks'),
    prevent_initial_call=True,
)
def login_toggle_password(n_clicks):
    if n_clicks and n_clicks % 2:
        return 'text', 'bi bi-eye-slash'
    return 'password', 'bi bi-eye'


@app.callback(
    [
        # alert open?, alert text, logged-in user id, page to go to
        Output('login_alert', 'is_open'),
        Output('login_alert', 'children'),
        Output('currentuserid', 'data'),
        Output('url', 'pathname', allow_duplicate=True),
    ],
    [
        Input('login_loginbtn', 'n_clicks'),
    ],
    [
        State('login_username', 'value'),
        State('login_password', 'value'),
    ],
    prevent_initial_call=True,
)
def login_user(loginbtn, username, password):
    # n_clicks is None/0 when Dash fires the callback while drawing the page
    if not loginbtn:
        raise PreventUpdate

    wrong_msg = 'Incorrect username or password. Please check and try again.'

    # >>> CHANGED: the four results are filled in below and returned ONCE at the
    # bottom, so this function can never return None by accident.
    # Order: alert_open, alert_text, userid, next_url
    result = [True, wrong_msg, no_update, no_update]

    if username and password:
        encrypted_password = hashlib.sha256(password.encode('utf-8')).hexdigest()

        # Also checks the employee roster: the account must be linked to an
        # active employee record.
        # Changed to t.emplo
        sql = """
            SELECT u.user_id, COALESCE(t.employee_active, FALSE) AS active
            FROM users u
            LEFT JOIN teacher t ON t.employee_id = u.employee_id 
            WHERE u.user_name = %s
              AND u.user_password = %s
              AND NOT u.user_delete_ind
        """
        values = [username, encrypted_password]
        cols = ['userid', 'active']

        try:
            df = db.getDataFromDB(sql, values, cols)
        except Exception as exc:
            # Shows the database problem on the page instead of failing silently
            print('LOGIN QUERY ERROR:', exc)
            df = None
            result = [True, f'Could not check your login: {exc}', no_update, no_update]

        if df is not None and df.shape[0]:
            if bool(df['active'][0]):
                # success: hide the alert, store the user id, go to the home page
                result = [False, '', int(df['userid'][0]), '/home']
            else:
                result = [
                    True,
                    'Your account is not linked to an active employee record. '
                    'Please contact the principal.',
                    no_update,
                    no_update,
                ]

    return result


# Optional: hides the error again once the user starts typing.
# Needs Dash 2.9 or newer for allow_duplicate. Delete this block if you don't want it.
@app.callback(
    Output('login_alert', 'is_open', allow_duplicate=True),
    Input('login_username', 'value'),
    Input('login_password', 'value'),
    prevent_initial_call=True,
)
def login_hide_alert(_u, _p):
    return False