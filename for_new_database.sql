--- for creating a new database

BEGIN;

CREATE TYPE sex_enum AS ENUM ('Female', 'Male');

-- ============ Academic year ============
CREATE TABLE academic_year (
    acad_year_id         SERIAL PRIMARY KEY,
    school_year          VARCHAR(9) NOT NULL UNIQUE
                         CHECK (school_year ~ '^[0-9]{4}-[0-9]{4}$'),
    acad_year_ended_ind  BOOLEAN NOT NULL DEFAULT FALSE,
    acad_year_end_date   DATE
);

-- At most one academic year can be open at any time
CREATE UNIQUE INDEX one_open_academic_year
    ON academic_year ((TRUE)) WHERE NOT acad_year_ended_ind;

-- ============ Staff and users ============
CREATE TABLE teacher (
    employee_id          SERIAL PRIMARY KEY,
    teacher_name         VARCHAR(70) UNIQUE,          -- "Last, First Middle"
    teacher_first_name   VARCHAR(70),
    teacher_middle_name  VARCHAR(70),
    teacher_last_name    VARCHAR(70),
    contact_number       VARCHAR(20),
    birthdate            DATE,
    address              TEXT,
    designation          VARCHAR(20) NOT NULL DEFAULT 'teacher'
                         CHECK (designation IN ('principal','teacher','nurse','coordinator')),
    employee_active      BOOLEAN NOT NULL DEFAULT TRUE,
    signup_code          VARCHAR(8) UNIQUE,
    teacher_delete_ind   BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE users (
    user_id           SERIAL PRIMARY KEY,
    user_name         VARCHAR(32) UNIQUE,
    user_password     VARCHAR(64) NOT NULL,
    user_modified_on  TIMESTAMP DEFAULT NOW(),
    user_delete_ind   BOOLEAN DEFAULT FALSE,
    employee_id       INTEGER UNIQUE REFERENCES teacher(employee_id)
);

-- ============ Students ============
CREATE TABLE student (
    student_lrn          BIGINT PRIMARY KEY
                         CONSTRAINT student_lrn_12_digits
                         CHECK (student_lrn BETWEEN 100000000000 AND 999999999999),
    student_last_name    VARCHAR(70) NOT NULL,
    student_first_name   VARCHAR(70) NOT NULL,
    student_middle_name  VARCHAR(70),
    student_birthdate    DATE,                        -- age is computed from this
    student_sex          sex_enum,
    student_address      VARCHAR(90),
    student_delete_ind   BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE health_record (
    record_id             SERIAL PRIMARY KEY,
    student_lrn           BIGINT REFERENCES student(student_lrn) ON UPDATE CASCADE,
    record_date           TIMESTAMP DEFAULT NOW(),
    nutritional_status    VARCHAR(20),
    risk_status           VARCHAR(20),
    dietary_restrictions  VARCHAR(70),
    allergy               VARCHAR(70),
    height                DECIMAL(5,2),
    weight                DECIMAL(5,2),
    bmi                   DECIMAL(4,2),
    z_score               DECIMAL(5,3)
);

-- ============ Quarters, classes, enrolment ============
CREATE TABLE program_cycle (
    cycle_id    SERIAL PRIMARY KEY,
    start_date  DATE,                                 -- set in Class Profiles > Quarter Dates
    end_date    DATE,
    semester    VARCHAR(70),
    CONSTRAINT program_cycle_dates_chk
        CHECK (start_date IS NULL OR end_date IS NULL OR start_date <= end_date)
);

CREATE TABLE student_class (
    class_id           SERIAL PRIMARY KEY,
    grade_level        INTEGER NOT NULL,
    student_section    VARCHAR(70) NOT NULL,
    school_year        VARCHAR(9) NOT NULL,
    cycle_id           INTEGER REFERENCES program_cycle(cycle_id),  -- unused by app
    employee_id        INTEGER REFERENCES teacher(employee_id),
    class_delete_ind   BOOLEAN DEFAULT FALSE,
    class_archive_ind  BOOLEAN NOT NULL DEFAULT FALSE
);

-- A section name is unique within an academic year
CREATE UNIQUE INDEX student_class_year_section_uq
    ON student_class (school_year, LOWER(BTRIM(student_section)))
    WHERE COALESCE(class_delete_ind, FALSE) = FALSE;

CREATE TABLE program_enrolment (
    enrolment_id      SERIAL PRIMARY KEY,
    enrolment_date    TIMESTAMP DEFAULT NOW(),
    enrolment_status  BOOLEAN NOT NULL DEFAULT TRUE,
    priority_level    VARCHAR(70),
    grade_level       INTEGER,
    student_section   VARCHAR(70),
    employee_id       INTEGER REFERENCES teacher(employee_id),
    cycle_id          INTEGER REFERENCES program_cycle(cycle_id),
    class_id          INTEGER REFERENCES student_class(class_id),
    student_lrn       BIGINT REFERENCES student(student_lrn) ON UPDATE CASCADE
);

-- ============ Meals ============
CREATE TABLE meal_plan (
    plan_id             SERIAL PRIMARY KEY,
    meal_type           VARCHAR(70),
    budget              DECIMAL(10,2),
    number_of_servings  INTEGER,
    effective_date      TIMESTAMP DEFAULT NOW(),
    plan_delete_ind     BOOLEAN NOT NULL DEFAULT FALSE
);

-- One active plan per service date
CREATE UNIQUE INDEX uq_meal_plan_active_service_date
    ON meal_plan ((effective_date::date))
    WHERE plan_delete_ind = FALSE;

CREATE TABLE meal (
    meal_id        SERIAL PRIMARY KEY,
    meal_name      VARCHAR(100) NOT NULL,
    meal_category  VARCHAR(30) NOT NULL
                   CHECK (meal_category IN
                       ('Vegetables', 'Meat & Protein', 'Soup', 'Fruits / Dessert')),
    calories       NUMERIC(8,2) NOT NULL CHECK (calories >= 0),
    meal_active    BOOLEAN NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX uq_meal_active_name_category
    ON meal (LOWER(BTRIM(meal_name)), meal_category)
    WHERE meal_active = TRUE;

CREATE TABLE allergen (
    allergen_id      SERIAL PRIMARY KEY,
    allergen_name    VARCHAR(70) NOT NULL UNIQUE,
    allergen_active  BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE meal_allergen (
    meal_id      INTEGER NOT NULL REFERENCES meal(meal_id) ON DELETE CASCADE,
    allergen_id  INTEGER NOT NULL REFERENCES allergen(allergen_id),
    PRIMARY KEY (meal_id, allergen_id)
);

-- One dish per category per plan
CREATE TABLE meal_plan_details (
    detail_id      SERIAL PRIMARY KEY,
    plan_id        INTEGER NOT NULL REFERENCES meal_plan(plan_id),
    meal_id        INTEGER NOT NULL REFERENCES meal(meal_id),
    meal_category  VARCHAR(30) NOT NULL
                   CHECK (meal_category IN
                       ('Vegetables', 'Meat & Protein', 'Soup', 'Fruits / Dessert')),
    created_at     TIMESTAMP NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_meal_plan_one_dish_per_category UNIQUE (plan_id, meal_category)
);

CREATE INDEX ix_meal_plan_details_meal_id ON meal_plan_details (meal_id);
CREATE INDEX ix_meal_plan_details_plan_id ON meal_plan_details (plan_id);

-- ============ Attendance ============
CREATE TABLE daily_log (
    log_id             SERIAL PRIMARY KEY,
    log_date           TIMESTAMP DEFAULT NOW(),
    attendance_status  BOOLEAN NOT NULL DEFAULT TRUE,
    enrolment_id       INTEGER REFERENCES program_enrolment(enrolment_id),
    plan_id            INTEGER REFERENCES meal_plan(plan_id),
    recorded_by        INTEGER REFERENCES users(user_id)
);

-- ============ Starting data ============
INSERT INTO academic_year (school_year) VALUES ('2026-2027');

INSERT INTO allergen (allergen_name) VALUES
    ('Milk'), ('Eggs'), ('Peanuts'), ('Tree nuts'), ('Soybeans'),
    ('Wheat'), ('Fish'), ('Crustaceans'), ('Mollusks'), ('Sesame');

COMMIT;

--- run this to assign youself as principal and have full access to the modules
INSERT INTO teacher (teacher_name, designation, signup_code)
VALUES ('Your Name', 'principal', 'ADMIN001')
RETURNING employee_id;