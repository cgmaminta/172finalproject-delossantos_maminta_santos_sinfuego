"""Shared academic-year helpers.  Save as  apps/academic_year.py
(next to dbconnect.py).  Used by Class Profiles, Student Details and
the School Health Records pages.
"""
import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from apps import dbconnect as db

QUARTERS = ["1st Quarter", "2nd Quarter", "3rd Quarter", "4th Quarter"]
FIRST_SCHOOL_YEAR = "2026-2027"

# SQL expressions that DERIVE age from the stored birthdate (age is not stored).
# Use with a student alias of `s`, or pass the column name you need.
def age_years_sql(col="s.student_birthdate"):
    return f"EXTRACT(YEAR FROM AGE(CURRENT_DATE, {col}))::int"


def age_months_sql(col="s.student_birthdate"):
    return (
        f"(EXTRACT(YEAR FROM AGE(CURRENT_DATE, {col})) * 12 "
        f"+ EXTRACT(MONTH FROM AGE(CURRENT_DATE, {col})))::int"
    )


def cycle_label(school_year, quarter):
    return f"{school_year} - {quarter}"


def school_year_from_semester(semester):
    """'2026-2027 - 1st Quarter' -> '2026-2027'."""
    text = (semester or "").strip()
    return text.rsplit(" - ", 1)[0].strip() if " - " in text else None


def quarter_from_semester(semester):
    text = (semester or "").strip()
    return text.rsplit(" - ", 1)[1].strip() if " - " in text else None


def next_school_year(school_year):
    start, end = (int(part) for part in school_year.split("-"))
    return f"{start + 1}-{end + 1}"


def ensure_quarter_cycles(school_year):
    """Create any missing quarter rows in program_cycle for the school year."""
    for quarter in QUARTERS:
        label = cycle_label(school_year, quarter)
        existing = db.getDataFromDB(
            """SELECT cycle_id FROM program_cycle
               WHERE LOWER(BTRIM(semester)) = LOWER(BTRIM(%s)) LIMIT 1""",
            [label], ["cycle_id"],
        )
        if existing is None or existing.empty:
            db.modifyDB("INSERT INTO program_cycle (semester) VALUES (%s)", [label])


def get_current_school_year():
    """The one open (not ended) academic year; created if none exists yet."""
    df = db.getDataFromDB(
        """SELECT school_year FROM academic_year
           WHERE NOT acad_year_ended_ind
           ORDER BY school_year DESC LIMIT 1""",
        [], ["school_year"],
    )
    if df is not None and not df.empty:
        year = str(df.iloc[0]["school_year"])
    else:
        latest = db.getDataFromDB(
            "SELECT school_year FROM academic_year ORDER BY school_year DESC LIMIT 1",
            [], ["school_year"],
        )
        year = (
            FIRST_SCHOOL_YEAR if latest is None or latest.empty
            else next_school_year(str(latest.iloc[0]["school_year"]))
        )
        db.modifyDB(
            "INSERT INTO academic_year (school_year) VALUES (%s) "
            "ON CONFLICT (school_year) DO NOTHING",
            [year],
        )
    ensure_quarter_cycles(year)
    return year


def is_year_ended(school_year):
    if not school_year:
        return False
    df = db.getDataFromDB(
        "SELECT acad_year_ended_ind FROM academic_year WHERE school_year = %s",
        [school_year], ["ended"],
    )
    return bool(df is not None and not df.empty and df.iloc[0]["ended"])


def get_school_year_options():
    """Dropdown options, newest first. Ended years are labelled."""
    get_current_school_year()  # makes sure at least one year exists
    df = db.getDataFromDB(
        """SELECT school_year, acad_year_ended_ind
           FROM academic_year ORDER BY school_year DESC""",
        [], ["school_year", "ended"],
    )
    options = []
    for _, row in df.iterrows():
        year = str(row["school_year"])
        label = f"{year} (ended)" if bool(row["ended"]) else f"{year} (current)"
        options.append({"label": label, "value": year})
    return options


def end_current_school_year():
    """Close the open year and open the next one. Returns (ended, new)."""
    ended = get_current_school_year()
    new_year = next_school_year(ended)
    # End first: the unique index allows only one open year at a time.
    db.modifyDB(
        """UPDATE academic_year
           SET acad_year_ended_ind = TRUE, acad_year_end_date = CURRENT_DATE
           WHERE school_year = %s""",
        [ended],
    )
    db.modifyDB(
        "INSERT INTO academic_year (school_year) VALUES (%s) "
        "ON CONFLICT (school_year) DO NOTHING",
        [new_year],
    )
    ensure_quarter_cycles(new_year)
    roll_over_classes(ended, new_year)
    return ended, new_year


# =============================================================================
# REOPENING THE LAST ENDED YEAR (undo for "End Academic Year")
# =============================================================================
def latest_ended_year():
    """The most recent academic year that has been ended, or None."""
    df = db.getDataFromDB(
        """SELECT school_year FROM academic_year
           WHERE acad_year_ended_ind
           ORDER BY school_year DESC LIMIT 1""",
        [], ["school_year"],
    )
    return None if df is None or df.empty else str(df.iloc[0]["school_year"])


def can_reopen_year(school_year):
    """True only for the latest ended year whose successor is the open year."""
    if not school_year or school_year != latest_ended_year():
        return False
    df = db.getDataFromDB(
        """SELECT 1 AS x FROM academic_year
           WHERE school_year = %s AND NOT acad_year_ended_ind""",
        [next_school_year(school_year)], ["x"],
    )
    return df is not None and not df.empty


def reopen_last_school_year():
    """Undo end_current_school_year(). Returns (reopened_year, removed_year).

    The next year is removed (its copied, empty classes and its year row), then
    the ended year is opened again. Refuses when the next year already has
    enrolments, so no real data is ever deleted. Raises ValueError on refusal.
    """
    year = latest_ended_year()
    if year is None:
        raise ValueError("There is no ended academic year to reopen.")
    if not can_reopen_year(year):
        raise ValueError(
            f"{year} cannot be reopened because the following academic year is not the open one."
        )

    new_year = next_school_year(year)
    df = db.getDataFromDB(
        """SELECT COUNT(*) AS n
           FROM program_enrolment pe
           JOIN student_class sc ON sc.class_id = pe.class_id
           WHERE sc.school_year = %s""",
        [new_year], ["n"],
    )
    enrolments = int(df.iloc[0]["n"]) if df is not None and not df.empty else 0
    if enrolments:
        raise ValueError(
            f"{new_year} already has {enrolments} enrolment record"
            f"{'s' if enrolments != 1 else ''}, so {year} cannot be reopened. "
            f"Remove those enrolments first, or keep working in {new_year}."
        )

    # Order matters: classes reference the year, and only one year may be open.
    db.modifyDB("DELETE FROM student_class WHERE school_year = %s", [new_year])
    db.modifyDB("DELETE FROM academic_year WHERE school_year = %s", [new_year])
    db.modifyDB(
        """UPDATE academic_year
           SET acad_year_ended_ind = FALSE, acad_year_end_date = NULL
           WHERE school_year = %s""",
        [year],
    )
    ensure_quarter_cycles(year)
    return year, new_year


# =============================================================================
# CLASSES BELONG TO AN ACADEMIC YEAR (not to a quarter)
# =============================================================================
def roll_over_classes(from_year, to_year):
    """Copy last year's grade x section x teacher combinations into a new year.

    Sections are stable from year to year but their students are not, so the
    new classes start EMPTY: students are enrolled into them again.
    Sections that already exist in the new year are skipped, so this is safe
    to run more than once. Returns nothing.
    """
    db.modifyDB(
        """INSERT INTO student_class (grade_level, student_section, school_year, employee_id)
           SELECT sc.grade_level, sc.student_section, %s,
                  CASE WHEN t.employee_id IS NOT NULL
                        AND COALESCE(t.teacher_delete_ind, FALSE) = FALSE
                       THEN sc.employee_id END
           FROM student_class sc
           LEFT JOIN teacher t ON t.employee_id = sc.employee_id
           WHERE sc.school_year = %s
             AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
             AND NOT EXISTS (
                 SELECT 1 FROM student_class n
                 WHERE n.school_year = %s
                   AND LOWER(BTRIM(n.student_section)) = LOWER(BTRIM(sc.student_section))
                   AND COALESCE(n.class_delete_ind, FALSE) = FALSE)""",
        [to_year, from_year, to_year],
    )


# =============================================================================
# QUARTER DATES (configured by hand for every academic year)
# =============================================================================
def today_manila():
    return datetime.datetime.now(ZoneInfo("Asia/Manila")).date()


def _to_date(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return pd.Timestamp(value).date()


def fmt_date(day):
    return f"{day.strftime('%b')} {day.day}, {day.year}" if day else "—"


def fmt_period(period):
    start, end = period
    return f"{fmt_date(start)} – {fmt_date(end)}" if start and end else None


def default_year_range(school_year):
    """Fallback period when quarter dates are not set: June 1 to March 31."""
    try:
        start_year, end_year = (int(part) for part in str(school_year).split("-"))
    except (ValueError, AttributeError):
        today = today_manila()
        return today.replace(month=1, day=1), today
    return datetime.date(start_year, 6, 1), datetime.date(end_year, 3, 31)


def get_quarter_periods(school_year):
    """{'1st Quarter': (start, end), ...}. (None, None) when a quarter is not set."""
    periods = {quarter: (None, None) for quarter in QUARTERS}
    df = db.getDataFromDB(
        "SELECT semester, start_date, end_date FROM program_cycle WHERE semester LIKE %s",
        [f"{school_year} - %"], ["semester", "start_date", "end_date"],
    )
    if df is not None and not df.empty:
        for _, row in df.iterrows():
            quarter = quarter_from_semester(row["semester"])
            if quarter in periods:
                periods[quarter] = (_to_date(row["start_date"]), _to_date(row["end_date"]))
    return periods


def validate_quarter_periods(periods):
    """Return an error message, or None when the dates are acceptable."""
    previous_end, previous_quarter = None, None
    for quarter in QUARTERS:
        start, end = periods.get(quarter, (None, None))
        if start is None and end is None:
            continue
        if start is None or end is None:
            return f"{quarter}: enter both a start date and an end date (or leave both blank)."
        if start > end:
            return f"{quarter}: the start date must be on or before the end date."
        if previous_end is not None and start <= previous_end:
            return f"{quarter} must start after {previous_quarter} ends."
        previous_end, previous_quarter = end, quarter
    return None


def save_quarter_periods(school_year, periods):
    """Validate and store the start/end date of every quarter. Returns an error or None."""
    error = validate_quarter_periods(periods)
    if error:
        return error
    ensure_quarter_cycles(school_year)
    for quarter in QUARTERS:
        start, end = periods.get(quarter, (None, None))
        db.modifyDB(
            """UPDATE program_cycle SET start_date = %s, end_date = %s
               WHERE LOWER(BTRIM(semester)) = LOWER(BTRIM(%s))""",
            [start, end, cycle_label(school_year, quarter)],
        )
    return None


def get_year_range(school_year):
    """First start to last end of the configured quarters, else the default range."""
    periods = get_quarter_periods(school_year)
    starts = [s for s, _ in periods.values() if s]
    ends = [e for _, e in periods.values() if e]
    if starts and ends:
        return min(starts), max(ends)
    return default_year_range(school_year)


def default_quarter(periods, today=None):
    """The quarter containing today; otherwise the latest one that has started."""
    today = today or today_manila()
    started = None
    for quarter in QUARTERS:
        start, end = periods.get(quarter, (None, None))
        if start is None or end is None:
            continue
        if start <= today <= end:
            return quarter
        if start <= today:
            started = quarter
    return started or QUARTERS[0]


def quarter_option_label(quarter, period):
    text = fmt_period(period)
    return f"{quarter} ({text})" if text else f"{quarter} (dates not set)"