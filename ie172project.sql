CREATE TYPE sex_enum AS ENUM ('Female', 'Male');

CREATE TABLE student(
	student_LRN serial primary key not null,
	student_name varchar(70) unique,
	student_age decimal(4,2),
	student_sex sex_enum,
	student_address varchar(90)
);


CREATE TABLE student (
    student_lrn          BIGINT PRIMARY KEY
                         CHECK (student_lrn BETWEEN 100000000000 AND 999999999999),
    student_last_name    VARCHAR(70) NOT NULL,
    student_first_name   VARCHAR(70) NOT NULL,
    student_middle_name  VARCHAR(70),
    student_age          NUMERIC(4,2),
    student_sex          sex_enum,
    student_address      VARCHAR(90),
    student_delete_ind   BOOLEAN DEFAULT FALSE
);


CREATE TABLE teacher(
	employee_id serial primary key not null,
	teacher_name varchar(70) unique
);
ALTER TABLE student
ADD student_delete_ind boolean not null default false;

ALTER TABLE teacher
ADD teacher_delete_ind boolean not null default false;

CREATE TABLE health_record(
	record_id serial primary key not null,
	student_LRN int REFERENCES student(student_LRN),
	record_date timestamp without time zone default now(),
	nutritional_status varchar(20),
	risk_status varchar(20),
	dietary_restrictions varchar(70),
	allergy varchar(70),
	height decimal(5,2),
	weight decimal(5,2),
	bmi decimal(4,2),
	z_score decimal(5,3)
);

CREATE TABLE program_cycle(
	cycle_id serial primary key not null,
	start_date timestamp without time zone default now(),
	end_date timestamp without time zone default now(),
	semester varchar(70)
);
CREATE TABLE program_enrolment (
	enrolment_id serial primary key not null,
	enrolment_date timestamp without time zone default now(),
	enrolment_status boolean not null default true,
	priority_level varchar(70),
	grade_level int,
	student_section varchar(70),
	employee_id int REFERENCES teacher(employee_id),
	cycle_id int REFERENCES program_cycle(cycle_id),
	student_LRN int REFERENCES student(student_LRN)
);

CREATE TABLE meal_plan (
    plan_id serial primary key not null,
    meal_type varchar(70),
	budget decimal(10,2),
	number_of_servings int,
    effective_date timestamp without time zone default now(), -- Should add the day as well, serving counts must show if active or not active
    plan_delete_ind boolean default false
);

CREATE TABLE daily_log (
	log_id serial primary key not null,
	log_date timestamp without time zone default now(),
	attendance_status boolean not null default true,
	enrolment_id int REFERENCES program_enrolment(enrolment_id),
	plan_id int REFERENCES meal_plan(plan_id)
);
CREATE TABLE users (
    user_id serial primary key not null,
    user_name varchar(32) unique,
	user_password varchar(64) not null,
	user_modified_on timestamp without time zone default now(),
    user_delete_ind boolean default false
);

-- ==========================================
-- 1. CREATE STUDENT CLASS TABLE
-- ==========================================

CREATE TABLE student_class (
    class_id SERIAL PRIMARY KEY,
    grade_level INTEGER NOT NULL,
    student_section VARCHAR(70) NOT NULL,
    cycle_id INTEGER REFERENCES program_cycle(cycle_id),
    employee_id INTEGER REFERENCES teacher(employee_id),
    class_delete_ind BOOLEAN DEFAULT FALSE
);


-- ==========================================
-- 2. ADD CLASS ID TO PROGRAM ENROLMENT
-- ==========================================

ALTER TABLE program_enrolment
ADD COLUMN class_id INTEGER REFERENCES student_class(class_id);

ALTER TABLE student_class
ADD COLUMN class_archive_ind BOOLEAN NOT NULL DEFAULT FALSE;

-- ============ LRN: serial -> BIGINT (no auto-numbering) ============
ALTER TABLE student ALTER COLUMN student_lrn DROP DEFAULT;
ALTER TABLE student ALTER COLUMN student_lrn TYPE BIGINT;
DROP SEQUENCE IF EXISTS student_student_lrn_seq;

-- The enrolment foreign key must match the new type
ALTER TABLE program_enrolment ALTER COLUMN student_lrn TYPE BIGINT;

-- ============ Names: three separate columns ============

-- ---- Option A: existing rows are test data ----
DELETE FROM program_enrolment;
DELETE FROM student;

ALTER TABLE student
    DROP COLUMN student_name,
    ADD COLUMN student_last_name   VARCHAR(70) NOT NULL,
    ADD COLUMN student_first_name  VARCHAR(70) NOT NULL,
    ADD COLUMN student_middle_name VARCHAR(70);

-- ---- Option B: keep existing rows (use this INSTEAD of Option A) ----
-- ALTER TABLE student
--     ADD COLUMN student_last_name   VARCHAR(70),
--     ADD COLUMN student_first_name  VARCHAR(70),
--     ADD COLUMN student_middle_name VARCHAR(70);
--
-- UPDATE student
-- SET student_last_name  = TRIM(SPLIT_PART(student_name, ',', 1)),
--     student_first_name = TRIM(SPLIT_PART(student_name, ',', 2));
--
-- ALTER TABLE student
--     ALTER COLUMN student_last_name  SET NOT NULL,
--     ALTER COLUMN student_first_name SET NOT NULL;
--
-- ALTER TABLE student DROP COLUMN student_name;

-- ============ Enforce a 12-digit LRN ============
-- (Option B users: fix any rows with non-12-digit LRNs first)
ALTER TABLE student
    ADD CONSTRAINT student_lrn_12_digits
    CHECK (student_lrn BETWEEN 100000000000 AND 999999999999);


SELECT conrelid::regclass AS table_name, conname AS constraint_name
FROM pg_constraint
WHERE confrelid = 'student'::regclass
  AND contype = 'f';

DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT c.conrelid::regclass AS tbl,
               c.conname,
               pg_get_constraintdef(c.oid) AS def
        FROM pg_constraint c
        WHERE c.confrelid = 'student'::regclass
          AND c.contype = 'f'
          AND pg_get_constraintdef(c.oid) NOT LIKE '%ON UPDATE%'
    LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.tbl, r.conname);
        EXECUTE format(
            'ALTER TABLE %s ADD CONSTRAINT %I %s ON UPDATE CASCADE',
            r.tbl, r.conname, r.def
        );
    END LOOP;
END $$;
SELECT conrelid::regclass AS table_name,
       conname AS constraint_name,
       CASE confupdtype WHEN 'c' THEN 'CASCADE' ELSE 'not cascade' END AS update_rule
FROM pg_constraint
WHERE confrelid = 'student'::regclass
  AND contype = 'f';


-- ==========================================
-- FIX STUDENT LRN DATA TYPES
-- ==========================================

-- Step 1: Drop the existing foreign keys

ALTER TABLE health_record
DROP CONSTRAINT IF EXISTS health_record_student_lrn_fkey;

ALTER TABLE program_enrolment
DROP CONSTRAINT IF EXISTS program_enrolment_student_lrn_fkey;


-- Step 2: Change both referencing columns to BIGINT

ALTER TABLE health_record
ALTER COLUMN student_lrn TYPE BIGINT;

ALTER TABLE program_enrolment
ALTER COLUMN student_lrn TYPE BIGINT;


-- Step 3: Recreate the foreign keys with ON UPDATE CASCADE

ALTER TABLE health_record
ADD CONSTRAINT health_record_student_lrn_fkey
FOREIGN KEY (student_lrn)
REFERENCES student(student_lrn)
ON UPDATE CASCADE;

ALTER TABLE program_enrolment
ADD CONSTRAINT program_enrolment_student_lrn_fkey
FOREIGN KEY (student_lrn)
REFERENCES student(student_lrn)
ON UPDATE CASCADE;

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

CREATE UNIQUE INDEX IF NOT EXISTS uq_student_class_section
	ON student_class (LOWER(BTRIM(student_section)))
	WHERE COALESCE(class_delete_ind, FALSE) = FALSE;

ALTER TABLE teacher
  ADD COLUMN IF NOT EXISTS designation VARCHAR(20) NOT NULL DEFAULT 'teacher'
      CHECK (designation IN ('principal','teacher','nurse','coordinator')),
  ADD COLUMN IF NOT EXISTS employee_active BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN IF NOT EXISTS signup_code VARCHAR(8) UNIQUE;

-- users now only needs the link to the roster
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS employee_id INTEGER UNIQUE REFERENCES teacher(employee_id);
---------------------

INSERT INTO teacher (teacher_name, designation)
VALUES ('Kate', 'principal')
RETURNING employee_id;

UPDATE users SET employee_id = 2
WHERE user_name = 'keyt';

ALTER TABLE teacher
ADD COLUMN IF NOT EXISTS teacher_first_name VARCHAR(70),
ADD COLUMN IF NOT EXISTS teacher_middle_name VARCHAR(70),
ADD COLUMN IF NOT EXISTS teacher_last_name VARCHAR(70),
ADD COLUMN IF NOT EXISTS contact_number VARCHAR(20),
ADD COLUMN IF NOT EXISTS birthdate DATE,
ADD COLUMN IF NOT EXISTS address TEXT;

-- Backfill existing names stored as: Last, First Middle
UPDATE teacher
SET
    teacher_last_name = NULLIF(
        BTRIM(SPLIT_PART(teacher_name, ',', 1)), ''
    ),
    teacher_first_name = NULLIF(
        SPLIT_PART(BTRIM(SPLIT_PART(teacher_name, ',', 2)), ' ', 1), ''
    ),
    teacher_middle_name = NULLIF(
        REGEXP_REPLACE(
            BTRIM(SPLIT_PART(teacher_name, ',', 2)),
            '^[^ ]+[[:space:]]*',
            ''
        ), ''
    )
WHERE teacher_name LIKE '%,%'
  AND (
      teacher_first_name IS NULL
      OR teacher_last_name IS NULL
  ); 

--- for commit

-- NEW FOR MEAL PLAN
ALTER TABLE meal_plan
	ALTER COLUMN plan_delete_ind SET DEFAULT FALSE;

UPDATE meal_plan
SET plan_delete_ind = FALSE
WHERE plan_delete_ind IS NULL;

ALTER TABLE meal_plan
    ALTER COLUMN plan_delete_ind SET NOT NULL;

DO $$
BEGIN
    IF EXISTS (
        SELECT effective_date::date
        FROM meal_plan
        WHERE plan_delete_ind = FALSE
        GROUP BY effective_date::date
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION
            'Meal Plans migration stopped: meal_plan contains multiple active plans for the same date. Review those rows before rerunning this migration.';
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_meal_plan_active_service_date
    ON meal_plan ((effective_date::date))
    WHERE plan_delete_ind = FALSE;

-- 2. Registered meal catalog.
CREATE TABLE IF NOT EXISTS meal (
    meal_id          SERIAL PRIMARY KEY,
    meal_name        VARCHAR(100) NOT NULL,
    meal_category    VARCHAR(30) NOT NULL
                     CHECK (meal_category IN
                         ('Vegetables', 'Meat & Protein', 'Soup', 'Fruits / Dessert')),
    calories         NUMERIC(8,2) NOT NULL CHECK (calories >= 0),
    meal_active      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_meal_active_name_category
    ON meal (LOWER(BTRIM(meal_name)), meal_category)
    WHERE meal_active = TRUE;

	
-- 3. Master list of possible allergens.
CREATE TABLE IF NOT EXISTS allergen (
    allergen_id      SERIAL PRIMARY KEY,
    allergen_name    VARCHAR(70) NOT NULL UNIQUE,
    allergen_active  BOOLEAN NOT NULL DEFAULT TRUE
);

INSERT INTO allergen (allergen_name) VALUES
    ('Milk'),
    ('Eggs'),
    ('Peanuts'),
    ('Tree nuts'),
    ('Soybeans'),
    ('Wheat'),
    ('Fish'),
    ('Crustaceans'),
    ('Mollusks'),
    ('Sesame')
ON CONFLICT (allergen_name) DO NOTHING;

-- 4. A meal can be associated with zero or multiple allergens.
CREATE TABLE IF NOT EXISTS meal_allergen (
    meal_id      INTEGER NOT NULL REFERENCES meal(meal_id) ON DELETE CASCADE,
    allergen_id  INTEGER NOT NULL REFERENCES allergen(allergen_id),
    PRIMARY KEY (meal_id, allergen_id)
);

-- 5. Daily plan details.
--    Exactly one dish per category per day is enforced by UNIQUE(plan_id,
--    meal_category), matching the requested workflow.
CREATE TABLE IF NOT EXISTS meal_plan_details (
    detail_id       SERIAL PRIMARY KEY,
    plan_id         INTEGER NOT NULL REFERENCES meal_plan(plan_id),
    meal_id         INTEGER NOT NULL REFERENCES meal(meal_id),
    meal_category   VARCHAR(30) NOT NULL
                    CHECK (meal_category IN
                        ('Vegetables', 'Meat & Protein', 'Soup', 'Fruits / Dessert')),
    created_at      TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_meal_plan_one_dish_per_category
        UNIQUE (plan_id, meal_category)
);

CREATE INDEX IF NOT EXISTS ix_meal_plan_details_meal_id
    ON meal_plan_details (meal_id);

CREATE INDEX IF NOT EXISTS ix_meal_plan_details_plan_id
    ON meal_plan_details (plan_id);

-- Run once, before deploying the new .py files.
-- 1) Quarters become a configurable date range (stored on program_cycle).
-- 2) Classes belong to an academic year instead of a quarter.
BEGIN;

ALTER TABLE program_cycle
    ADD COLUMN IF NOT EXISTS start_date DATE,
    ADD COLUMN IF NOT EXISTS end_date   DATE;

ALTER TABLE program_cycle DROP CONSTRAINT IF EXISTS program_cycle_dates_chk;
ALTER TABLE program_cycle
    ADD CONSTRAINT program_cycle_dates_chk
    CHECK (start_date IS NULL OR end_date IS NULL OR start_date <= end_date);

ALTER TABLE student_class ADD COLUMN IF NOT EXISTS school_year VARCHAR(9);

-- Existing classes: take the year from the quarter they were created under.
UPDATE student_class sc
SET    school_year = BTRIM(SPLIT_PART(pc.semester, ' - ', 1))
FROM   program_cycle pc
WHERE  pc.cycle_id = sc.cycle_id
  AND  sc.school_year IS NULL;

-- Anything left over (no cycle): put it in the current open year.
UPDATE student_class
SET    school_year = (SELECT school_year FROM academic_year
                      WHERE NOT acad_year_ended_ind
                      ORDER BY school_year DESC LIMIT 1)
WHERE  school_year IS NULL;

ALTER TABLE student_class ALTER COLUMN school_year SET NOT NULL;

-- cycle_id is no longer used by the app; keep the column but stop requiring it.
ALTER TABLE student_class ALTER COLUMN cycle_id DROP NOT NULL;

-- A section name is unique within an academic year (it repeats every year).
-- If this fails, two live classes share a section in the same year: fix or
-- soft-delete one, then re-run. Also drop any older UNIQUE constraint on
-- student_section alone, or sections could not carry over to the next year.
CREATE UNIQUE INDEX IF NOT EXISTS student_class_year_section_uq
    ON student_class (school_year, LOWER(BTRIM(student_section)))
    WHERE COALESCE(class_delete_ind, FALSE) = FALSE;

COMMIT;

-- Then set each quarter's dates in the app: Class Profiles > Quarter Dates.

---- ayaw mo macommit ah

--- konting update para makeep kung sino nagrecord ng attendance, run this block lang
ALTER TABLE daily_log
    ADD COLUMN IF NOT EXISTS recorded_by integer REFERENCES users(user_id);
--- block ends 
