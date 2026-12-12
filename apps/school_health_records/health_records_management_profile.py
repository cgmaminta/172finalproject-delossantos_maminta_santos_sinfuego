
# OLD PAGE; NOT DEPENDENT ON ANY PAGES
# DISREGARD

import dash_bootstrap_components as dbc
from dash import dcc, html

PATH_PREFIX = "/school_health_records/health_records_management_profile"
BACK_PATH = "/school_health_records/health_records_management"

layout = html.Div(
    dbc.Alert(
        [
            "This page has moved. Classes are now listed on ",
            dcc.Link("Health Records Management", href=BACK_PATH),
            ", with a quarter filter.",
        ],
        color="info",
    )
)