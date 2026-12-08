-- =============================================================================
-- SAMPLE DATA FOR THE SCHOOL FEEDING PROGRAM
-- Run after the schema has been created. Safe to run more than once.
--
-- Prerequisite: a program_cycle row named '2026-2027 - <quarter>' must exist
-- (the Class Profiles page creates these when a class is first saved).
-- =============================================================================


-- 1. TEACHERS
INSERT INTO teacher (teacher_name, teacher_first_name, teacher_middle_name, teacher_last_name,
                     designation, employee_active, contact_number, birthdate, address)
VALUES
    ('Villanueva, Rosa Mae',  'Rosa',   'Mae',   'Villanueva', 'teacher',     TRUE, '09171234501', '1985-04-12', 'Quezon City'),
    ('Bautista, Jose Miguel', 'Jose',   'Miguel', 'Bautista',  'teacher',     TRUE, '09171234502', '1989-09-30', 'Manila'),
    ('Ramos, Liza Ann',       'Liza',   'Ann',   'Ramos',      'teacher',     TRUE, '09171234503', '1992-01-17', 'Makati'),
    ('Aquino, Marlon Dave',   'Marlon', 'Dave',  'Aquino',     'nurse',       TRUE, '09171234504', '1980-06-05', 'Pasig'),
    ('Flores, Grace Anne',    'Grace',  'Anne',  'Flores',     'coordinator', TRUE, '09171234505', '1987-11-22', 'Caloocan')
ON CONFLICT (teacher_name) DO NOTHING;


-- 2. USERS (password for all sample logins: password123)
INSERT INTO users (user_name, user_password, employee_id)
SELECT v.uname,
       encode(sha256(convert_to('password123', 'UTF8')), 'hex'),
       t.employee_id
FROM (VALUES
    ('rvillanueva',  'Villanueva, Rosa Mae'),
    ('jbautista',    'Bautista, Jose Miguel'),
    ('nurse_marlon', 'Aquino, Marlon Dave')
) AS v(uname, tname)
JOIN teacher t ON t.teacher_name = v.tname
ON CONFLICT (user_name) DO NOTHING;


-- 3. STUDENTS
INSERT INTO student (student_lrn, student_last_name, student_first_name, student_middle_name,
                     student_birthdate, student_sex, student_address)
VALUES
    (100000000001, 'Dela Cruz', 'Juan',   'Santos', '2018-03-12', 'Male',   'Quezon City'),
    (100000000002, 'Reyes',     'Maria',  'Lopez',  '2018-07-24', 'Female', 'Quezon City'),
    (100000000003, 'Garcia',    'Pedro',  NULL,     '2018-01-05', 'Male',   'Manila'),
    (100000000004, 'Santos',    'Ana',    'Cruz',   '2018-11-18', 'Female', 'Caloocan'),
    (100000000005, 'Mendoza',   'Luis',   'Ramos',  '2018-05-30', 'Male',   'Makati'),
    (100000000006, 'Torres',    'Carlo',  'Lim',    '2017-02-14', 'Male',   'Quezon City'),
    (100000000007, 'Cruz',      'Bea',    'Gomez',  '2017-09-02', 'Female', 'Pasig'),
    (100000000008, 'Ocampo',    'Miguel', NULL,     '2016-06-21', 'Male',   'Marikina'),
    (100000000009, 'Lim',       'Sophia', 'Tan',    '2016-12-08', 'Female', 'Quezon City'),
    (100000000010, 'Reyes',     'Daniel', 'Cruz',   '2016-03-17', 'Male',   'Caloocan')
ON CONFLICT (student_lrn) DO NOTHING;


-- 4. CLASSES (sections)
INSERT INTO student_class (grade_level, student_section, cycle_id, employee_id)
SELECT v.grade,
       v.section,
       (SELECT cycle_id FROM program_cycle
         WHERE semester LIKE '2026-2027 - %'
         ORDER BY cycle_id LIMIT 1),
       (SELECT employee_id FROM teacher WHERE teacher_name = v.tname)
FROM (VALUES
    (1, 'Sampaguita', 'Villanueva, Rosa Mae'),
    (1, 'Rizal',      'Ramos, Liza Ann'),
    (2, 'Rose',       'Bautista, Jose Miguel'),
    (2, 'Dahlia',     'Ramos, Liza Ann'),
    (3, 'Mabini',     'Flores, Grace Anne')
) AS v(grade, section, tname)
WHERE NOT EXISTS (
    SELECT 1 FROM student_class c
    WHERE LOWER(BTRIM(c.student_section)) = LOWER(v.section)
      AND COALESCE(c.class_delete_ind, FALSE) = FALSE
);


-- 5. PROGRAM ENROLMENT (each student joins one class)
INSERT INTO program_enrolment (student_lrn, grade_level, student_section,
                               employee_id, cycle_id, class_id)
SELECT s.student_lrn, c.grade_level, c.student_section,
       c.employee_id, c.cycle_id, c.class_id
FROM (VALUES
    (100000000001::BIGINT, 'Sampaguita'),
    (100000000002::BIGINT, 'Sampaguita'),
    (100000000003::BIGINT, 'Sampaguita'),
    (100000000004::BIGINT, 'Rizal'),
    (100000000005::BIGINT, 'Rizal'),
    (100000000006::BIGINT, 'Rose'),
    (100000000007::BIGINT, 'Dahlia'),
    (100000000008::BIGINT, 'Mabini'),
    (100000000009::BIGINT, 'Mabini'),
    (100000000010::BIGINT, 'Mabini')
) AS m(student_lrn, section)
JOIN student s ON s.student_lrn = m.student_lrn
JOIN student_class c
  ON LOWER(BTRIM(c.student_section)) = LOWER(m.section)
 AND COALESCE(c.class_delete_ind, FALSE) = FALSE
WHERE NOT EXISTS (
    SELECT 1 FROM program_enrolment pe WHERE pe.student_lrn = m.student_lrn
);


-- 6. MEAL CATALOG
INSERT INTO meal (meal_name, meal_category, calories)
SELECT v.name, v.category, v.kcal
FROM (VALUES
    ('Adobong Sitaw',        'Vegetables',        60),
    ('Ginisang Ampalaya',    'Vegetables',        55),
    ('Ginataang Kalabasa',   'Vegetables',        90),
    ('Chopsuey',             'Vegetables',        75),
    ('Chicken Tinola',       'Soup',             180),
    ('Sinigang na Baboy',    'Soup',             250),
    ('Beef Nilaga',          'Soup',             230),
    ('Chicken Arroz Caldo',  'Soup',             260),
    ('Chicken Adobo',        'Meat & Protein',   320),
    ('Pork Tocino',          'Meat & Protein',   290),
    ('Fried Fish (Tilapia)', 'Meat & Protein',   210),
    ('Chicken Inasal',       'Meat & Protein',   340),
    ('Pork Adobo',           'Meat & Protein',   330),
    ('Banana',               'Fruits / Dessert', 105),
    ('Mango',                'Fruits / Dessert', 100),
    ('Papaya',               'Fruits / Dessert',  60),
    ('Watermelon',           'Fruits / Dessert',  50)
) AS v(name, category, kcal)
WHERE NOT EXISTS (
    SELECT 1 FROM meal m
    WHERE LOWER(BTRIM(m.meal_name)) = LOWER(v.name)
      AND m.meal_category = v.category
      AND m.meal_active = TRUE
);


-- 7. ALLERGENS
INSERT INTO allergen (allergen_name) VALUES
    ('Milk'), ('Eggs'), ('Peanuts'), ('Tree nuts'), ('Soybeans'),
    ('Wheat'), ('Fish'), ('Crustaceans'), ('Mollusks'), ('Sesame')
ON CONFLICT (allergen_name) DO NOTHING;


-- 8. MEAL ALLERGENS
INSERT INTO meal_allergen (meal_id, allergen_id)
SELECT m.meal_id, a.allergen_id
FROM (VALUES
    ('Fried Fish (Tilapia)', 'Fish'),
    ('Chicken Arroz Caldo',  'Eggs'),
    ('Chopsuey',             'Soybeans'),
    ('Chopsuey',             'Wheat'),
    ('Chicken Inasal',       'Soybeans')
) AS v(mname, aname)
JOIN meal m ON m.meal_name = v.mname
JOIN allergen a ON a.allergen_name = v.aname
ON CONFLICT DO NOTHING;


-- 9. MEAL PLANS (past 7 weekdays, one per day)
INSERT INTO meal_plan (meal_type, budget, number_of_servings, effective_date)
SELECT 'Sample Plan', 25.00, 50, d::date + TIME '00:00'
FROM generate_series(CURRENT_DATE - 7, CURRENT_DATE - 1, INTERVAL '1 day') AS g(d)
WHERE EXTRACT(ISODOW FROM d) < 6
  AND NOT EXISTS (
      SELECT 1 FROM meal_plan mp
      WHERE mp.plan_delete_ind = FALSE
        AND mp.effective_date::date = d::date
  );


-- 10. MEAL PLAN DISHES (one dish per category for each sample plan)
INSERT INTO meal_plan_details (plan_id, meal_id, meal_category)
SELECT mp.plan_id, pick.meal_id, pick.meal_category
FROM meal_plan mp
CROSS JOIN LATERAL (
    SELECT DISTINCT ON (meal_category) meal_id, meal_category
    FROM meal
    WHERE meal_active = TRUE
    ORDER BY meal_category, RANDOM()
) pick
WHERE mp.meal_type = 'Sample Plan'
  AND NOT EXISTS (
      SELECT 1 FROM meal_plan_details d WHERE d.plan_id = mp.plan_id
  );


-- 11. DAILY LOG (past 7 weekdays, about 85% present)
INSERT INTO daily_log (log_date, attendance_status, enrolment_id)
SELECT d::date + TIME '07:00',
       random() > 0.15,
       pe.enrolment_id
FROM program_enrolment pe
CROSS JOIN generate_series(CURRENT_DATE - 7, CURRENT_DATE - 1, INTERVAL '1 day') AS g(d)
WHERE pe.student_lrn BETWEEN 100000000001 AND 100000000010
  AND EXTRACT(ISODOW FROM d) < 6
  AND NOT EXISTS (
      SELECT 1 FROM daily_log dl
      WHERE dl.enrolment_id = pe.enrolment_id
        AND dl.log_date::date = d::date
  );


-- 12. HEALTH RECORDS
INSERT INTO health_record (student_lrn, nutritional_status, risk_status,
                           dietary_restrictions, allergy, height, weight, bmi, z_score)
SELECT v.student_lrn, v.nutritional_status, v.risk_status,
       v.dietary_restrictions, v.allergy, v.height, v.weight, v.bmi, v.z_score
FROM (VALUES
    (100000000001::BIGINT, 'Normal',   'Low',    NULL,         'Milk',         118.50, 22.40, 15.95, -0.412),
    (100000000002::BIGINT, 'Normal',   'Medium', NULL,         'Eggs',         115.00, 19.80, 14.97, -0.875),
    (100000000003::BIGINT, 'Wasted',   'High',   'Low sodium', NULL,           112.00, 16.10, 12.83, -1.650),
    (100000000004::BIGINT, 'Normal',   'Low',    NULL,         'Peanuts',      117.00, 21.50, 15.71, -0.530),
    (100000000005::BIGINT, 'Wasted',   'Medium', 'No pork',    'Crustaceans',  120.00, 18.00, 12.50, -1.205),
    (100000000006::BIGINT, 'Normal',   'Low',    NULL,         NULL,           121.00, 24.00, 16.40, -0.210),
    (100000000007::BIGINT, 'Normal',   'Low',    'Vegetarian', NULL,           119.00, 23.00, 16.24, -0.330),
    (100000000008::BIGINT, 'Stunted',  'High',   NULL,         'Crustaceans',  110.00, 17.50, 14.46, -1.850),
    (100000000009::BIGINT, 'Normal',   'Medium', NULL,         'Milk',         123.00, 25.00, 16.52, -0.610),
    (100000000010::BIGINT, 'Wasted',   'Medium', 'Low sodium', NULL,           113.00, 19.50, 15.27, -1.120)
) AS v(student_lrn, nutritional_status, risk_status, dietary_restrictions,
       allergy, height, weight, bmi, z_score)
WHERE NOT EXISTS (
    SELECT 1 FROM health_record h WHERE h.student_lrn = v.student_lrn
);