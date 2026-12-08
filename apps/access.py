from apps import dbconnect as db

# Which modules each designation can open.
# Edit this dictionary to change who can access what.
ACCESS = {
    'principal':   ['home', 'profile', 'users', 'health', 'reports',
                    'class_profiles', 'student_details', 'daily_log', 'meal_plans'],
    'teacher':     ['home', 'profile', 'class_profiles', 'student_details', 'daily_log',
                    'health', 'reports', 'meal_plans'],
    'nurse':       ['home', 'profile', 'users', 'health', 'reports',
                    'class_profiles', 'student_details', 'daily_log', 'meal_plans'],
    'coordinator': ['home', 'profile', 'users', 'health', 'reports',
                    'class_profiles', 'student_details', 'daily_log', 'meal_plans'],
}

DESIGNATIONS = {
    'principal': 'Principal',
    'teacher': 'Teacher',
    'nurse': 'School Nurse',
    'coordinator': 'Program Coordinator',
}

# >>> ADDED: False = a teacher only sees the sections they handle.
# True = a teacher can VIEW every section (class list and class pages),
# but can still only EDIT their own.
TEACHERS_VIEW_ALL_SECTIONS = False


def get_module(pathname):
    # Finds which module a page belongs to
    if pathname in [None, '/', '/home']:
        return 'home'
    elif pathname == '/profile':
        return 'profile'
    elif pathname == '/user_management':
        return 'users'
    elif pathname.startswith('/school_health_records/'):
        return 'health'
    elif pathname.startswith('/reports/'):
        return 'reports'
    elif pathname.startswith('/class_profiles/'):
        return 'class_profiles'
    elif pathname.startswith('/student-details/'):
        return 'student_details'
    # >>> ADDED: the Student Directory page (student_details_management.py)
    elif pathname.startswith('/student_details/'):
        return 'student_details'
    elif pathname.startswith('/daily_log/'):
        return 'daily_log'
    elif pathname.startswith('/meal_plans/'):
        return 'meal_plans'
    return None


def can_access(designation, pathname):
    module = get_module(pathname)

    # Unknown page: let index.py show its normal 404
    if module is None:
        return True

    return module in ACCESS.get(designation, [])


def get_user(userid):
    # Looks up the logged-in user and their employee record in the database.
    # The role is read from the roster every time, not from the browser,
    # so the principal's changes take effect right away.
    if userid is None or userid < 0:
        return None

    sql = """
        SELECT u.user_id, u.user_name, u.employee_id, t.teacher_name, t.designation
        FROM users u
        JOIN teacher t ON t.employee_id = u.employee_id
        WHERE u.user_id = %s
          AND NOT u.user_delete_ind
          AND t.employee_active
    """
    values = [int(userid)]
    cols = ['userid', 'username', 'employeeid', 'name', 'designation']
    df = db.getDataFromDB(sql, values, cols)

    if df.shape[0] == 0:
        return None

    return {
        'userid': int(df['userid'][0]),
        'username': df['username'][0],
        'employeeid': int(df['employeeid'][0]),
        'name': df['name'][0],
        'designation': df['designation'][0],
    }


def my_class_ids(user):
    # Classes a teacher handles. The principal, nurse, and coordinator get
    # None, which means they can view all classes.
    if user is None:
        return []
    if user['designation'] in ('principal', 'nurse', 'coordinator'):
        return None
    if user['designation'] != 'teacher':
        return []

    sql = """
        SELECT class_id
        FROM student_class
        WHERE employee_id = %s
          AND COALESCE(class_delete_ind, FALSE) = FALSE
          AND COALESCE(class_archive_ind, FALSE) = FALSE
    """
    values = [user['employeeid']]
    cols = ['class_id']
    df = db.getDataFromDB(sql, values, cols)

    return [int(x) for x in df['class_id']]


def can_edit_class(user, class_id):
    # Use this inside EVERY save / edit / delete / add callback
    if user is None:
        return False
    if user['designation'] == 'principal':
        return True
    if user['designation'] == 'teacher':
        return int(class_id) in my_class_ids(user)
    return False


# >>> ADDED: helpers used by the class, student and daily log pages

def can_view_class(user, class_id):
    # Who may open a class page
    if user is None:
        return False
    if user['designation'] in ('principal', 'nurse', 'coordinator'):
        return True
    if user['designation'] == 'teacher':
        return TEACHERS_VIEW_ALL_SECTIONS or can_edit_class(user, class_id)
    return False


def scope_employee_id(user):
    # For SQL filters on class lists:   AND (%s IS NULL OR sc.employee_id = %s)
    # None  = no filter (sees every section)
    # id    = only the sections of that employee
    # -1    = sees nothing
    if user is None:
        return -1
    if user['designation'] in ('principal', 'nurse', 'coordinator'):
        return None
    if user['designation'] == 'teacher':
        return None if TEACHERS_VIEW_ALL_SECTIONS else user['employeeid']
    return -1


def own_employee_id(user):
    # Same idea, but ignores TEACHERS_VIEW_ALL_SECTIONS.
    # Used by the Student Directory, which only lists a teacher's own students.
    if user is None:
        return -1
    if user['designation'] in ('principal', 'nurse', 'coordinator'):
        return None
    if user['designation'] == 'teacher':
        return user['employeeid']
    return -1


def can_edit_student(user, lrn):
    # A teacher can edit a student only if the student is enrolled in one of
    # their own classes. The principal can edit any student.
    if user is None:
        return False
    if user['designation'] == 'principal':
        return True
    if user['designation'] != 'teacher':
        return False

    sql = """
        SELECT 1
        FROM program_enrolment pe
        JOIN student_class sc ON sc.class_id = pe.class_id
        WHERE pe.student_lrn = %s
          AND COALESCE(pe.enrolment_status, TRUE) = TRUE
          AND COALESCE(sc.class_delete_ind, FALSE) = FALSE
          AND sc.employee_id = %s
        LIMIT 1
    """
    df = db.getDataFromDB(sql, [int(lrn), user['employeeid']], ['found'])

    return df.shape[0] > 0


def can_edit_enrolment(user, enrolment_id):
    # Checks the class that an enrolment record belongs to
    df = db.getDataFromDB(
        "SELECT class_id FROM program_enrolment WHERE enrolment_id = %s",
        [int(enrolment_id)], ['class_id']
    )

    if df.shape[0] == 0:
        return False

    return can_edit_class(user, int(df['class_id'][0]))

# Employee-roster permissions. Coordinators and nurses may view the roster,
# but only the principal may create or change employee records.
def can_view_employee_roster(user):
    return user is not None and user.get('designation') in (
        'principal', 'nurse', 'coordinator'
    )


def can_manage_employees(user):
    return user is not None and user.get('designation') == 'principal'


def can_add_class(user):
    return user is not None and user.get('designation') in ('principal', 'teacher')
