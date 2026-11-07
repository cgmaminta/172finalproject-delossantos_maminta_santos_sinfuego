-- =============================================================================
-- MIGRATION: academic years + student birthdate
-- Run once, in this order. Steps 1-2 are safe to run before deploying the code.
-- =============================================================================

-- 1) STUDENT BIRTHDATE ---------------------------------------------------------
-- Age is no longer stored; it is derived from the birthdate when queried.
ALTER TABLE student ADD COLUMN IF NOT EXISTS student_birthdate date;

-- 2) ACADEMIC YEAR TABLE -------------------------------------------------------
CREATE TABLE IF NOT EXISTS academic_year (
    acad_year_id         serial PRIMARY KEY,
    school_year          varchar(9) NOT NULL UNIQUE
                         CHECK (school_year ~ '^[0-9]{4}-[0-9]{4}$'),
    acad_year_ended_ind  boolean NOT NULL DEFAULT FALSE,
    acad_year_end_date   date
);

-- At most ONE academic year can be open (not ended) at any time.
CREATE UNIQUE INDEX IF NOT EXISTS one_open_academic_year
    ON academic_year ((TRUE)) WHERE NOT acad_year_ended_ind;

-- The program starts at 2026-2027.
INSERT INTO academic_year (school_year) VALUES ('2026-2027')
ON CONFLICT (school_year) DO NOTHING;

-- 3) AFTER THE NEW CODE IS DEPLOYED AND BIRTHDATES ARE FILLED IN ---------------
-- Existing students only have a whole-number age, so their birthdate cannot be
-- recovered automatically. Enter birthdates in Student Details first, then:
--
ALTER TABLE student DROP COLUMN student_age;
--
-- NOTE: student_class.class_archive_ind is no longer written by the app, but
-- it is NOT dropped here because pages I haven't seen (Daily Log, Meal Plans,
-- Reports, Program Enrolment) may still filter on it.

--- CREATE UNIQUE INDEX IF NOT EXISTS uq_student_class_section
	--- ON student_class (LOWER(BTRIM(student_section)))
	--- WHERE COALESCE(class_delete_ind, FALSE) = FALSE;