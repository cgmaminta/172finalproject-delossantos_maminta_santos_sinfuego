"""Retired page.

Classes no longer belong to a quarter, so the per-quarter class list was merged
into Health Records Management (school year + quarter filter). This stub only
keeps old links and existing imports working. Once nothing in index.py points
here you can delete this file.
"""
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