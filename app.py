from flask import Flask, request, jsonify, render_template, session
from database import init_db, get_db
import hashlib
import os
import re

app = Flask(__name__)
app.secret_key = os.urandom(24)

init_db()


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def is_valid_email(email: str) -> bool:
    return bool(re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email))


# ── Page routes ──────────────────────────────────────────────────────────────

@app.route('/')
@app.route('/login')
def login_page():
    return render_template('login.html')

@app.route('/signup')
def signup_page():
    return render_template('signup.html')

@app.route('/forgot')
def forgot_page():
    return render_template('forgot.html')


@app.route('/dashboard')
def dashboard_page():
    if 'user_id' not in session:
        return render_template('login.html')

    if session.get('role') == 'admin':
        return admin_dashboard()

    db = get_db()
    uid = session['user_id']
    total      = db.execute('SELECT COUNT(*) FROM service_requests WHERE user_id=?', (uid,)).fetchone()[0]
    pending    = db.execute("SELECT COUNT(*) FROM service_requests WHERE user_id=? AND status='Pending'",    (uid,)).fetchone()[0]
    inprogress = db.execute("SELECT COUNT(*) FROM service_requests WHERE user_id=? AND status='In Progress'", (uid,)).fetchone()[0]
    resolved   = db.execute("SELECT COUNT(*) FROM service_requests WHERE user_id=? AND status='Resolved'",   (uid,)).fetchone()[0]
    recent     = db.execute('SELECT * FROM service_requests WHERE user_id=? ORDER BY created_at DESC LIMIT 5', (uid,)).fetchall()
    submitted_feedback = db.execute(
        "SELECT f.*, sr.subject as req_subject FROM feedback f "
        "JOIN service_requests sr ON f.request_id=sr.id "
        "WHERE f.user_id=? ORDER BY f.created_at DESC",
        (uid,)
    ).fetchall()

    return render_template('dashboard.html',
                           name=session.get('name'),
                           role=session.get('role'),
                           email=session.get('email'),
                           total=total,
                           pending=pending,
                           inprogress=inprogress,
                           resolved=resolved,
                           recent=recent,
                           submitted_feedback=submitted_feedback)


def admin_dashboard():
    db = get_db()
    total      = db.execute('SELECT COUNT(*) FROM service_requests').fetchone()[0]
    high_pri   = db.execute("SELECT COUNT(*) FROM service_requests WHERE priority='High' AND status != 'Resolved'").fetchone()[0]
    open_count = db.execute("SELECT COUNT(*) FROM service_requests WHERE status IN ('Pending','Open')").fetchone()[0]
    inprogress = db.execute("SELECT COUNT(*) FROM service_requests WHERE status='In Progress'").fetchone()[0]
    resolved   = db.execute("SELECT COUNT(*) FROM service_requests WHERE status='Resolved'").fetchone()[0]

    high_reqs = db.execute(
        "SELECT sr.*, u.name as submitter FROM service_requests sr "
        "JOIN users u ON sr.user_id=u.id "
        "WHERE sr.priority='High' AND sr.status != 'Resolved' ORDER BY sr.created_at DESC"
    ).fetchall()

    all_reqs = db.execute(
        "SELECT sr.*, u.name as submitter FROM service_requests sr "
        "JOIN users u ON sr.user_id=u.id "
        "WHERE sr.status != 'Resolved' "
        "ORDER BY sr.created_at DESC LIMIT 20"
    ).fetchall()

    resolved_reqs = db.execute(
        "SELECT sr.*, u.name as submitter FROM service_requests sr "
        "JOIN users u ON sr.user_id=u.id "
        "WHERE sr.status = 'Resolved' ORDER BY sr.updated_at DESC LIMIT 20"
    ).fetchall()

    # Grouped issues: same subject + location, 3+ unresolved requests
    grouped_issues = db.execute(
        "SELECT sr.subject, sr.location, sr.category, "
        "COUNT(*) as report_count, "
        "GROUP_CONCAT(sr.id) as req_ids, "
        "GROUP_CONCAT(u.name, '||') as submitters, "
        "MIN(sr.created_at) as first_reported, "
        "MAX(sr.assigned_to) as assigned_to "
        "FROM service_requests sr "
        "JOIN users u ON sr.user_id = u.id "
        "WHERE sr.status != 'Resolved' "
        "GROUP BY sr.subject, sr.location "
        "HAVING COUNT(*) >= 3 "
        "ORDER BY report_count DESC, first_reported ASC"
    ).fetchall()

    dup_alert = db.execute(
        "SELECT COUNT(*) FROM ("
        "  SELECT subject, location FROM service_requests "
        "  WHERE status != 'Resolved' "
        "  GROUP BY subject, location HAVING COUNT(*) >= 3"
        ")"
    ).fetchone()[0]

    # Category breakdown for mini chart
    category_stats = db.execute(
        "SELECT category, COUNT(*) as cnt FROM service_requests GROUP BY category ORDER BY cnt DESC LIMIT 6"
    ).fetchall()

    # Recent feedback
    recent_feedback = db.execute(
        "SELECT f.*, u.name as user_name, sr.subject as req_subject "
        "FROM feedback f "
        "JOIN users u ON f.user_id=u.id "
        "JOIN service_requests sr ON f.request_id=sr.id "
        "ORDER BY f.created_at DESC LIMIT 5"
    ).fetchall()

    avg_rating = db.execute("SELECT AVG(rating) FROM feedback").fetchone()[0]

    return render_template('admin_dashboard.html',
                           name=session.get('name'),
                           role=session.get('role'),
                           total=total,
                           high_pri=high_pri,
                           open_count=open_count,
                           inprogress=inprogress,
                           resolved=resolved,
                           high_reqs=high_reqs,
                           all_reqs=all_reqs,
                           resolved_reqs=resolved_reqs,
                           grouped_issues=grouped_issues,
                           dup_alert=dup_alert,
                           category_stats=category_stats,
                           recent_feedback=recent_feedback,
                           avg_rating=round(avg_rating, 1) if avg_rating else None)


@app.route('/admin/all-requests')
def admin_all_requests():
    if 'user_id' not in session or session.get('role') != 'admin':
        return render_template('login.html')

    search = request.args.get('q', '').strip()
    status_filter = request.args.get('status', '').strip()
    priority_filter = request.args.get('priority', '').strip()
    db = get_db()

    query = ("SELECT sr.*, u.name as submitter FROM service_requests sr "
             "JOIN users u ON sr.user_id=u.id WHERE 1=1 ")
    params = []

    if search:
        query += "AND (sr.subject LIKE ? OR sr.category LIKE ? OR sr.location LIKE ? OR u.name LIKE ?) "
        params += [f'%{search}%', f'%{search}%', f'%{search}%', f'%{search}%']
    if status_filter:
        query += "AND sr.status=? "
        params.append(status_filter)
    if priority_filter:
        query += "AND sr.priority=? "
        params.append(priority_filter)

    query += "ORDER BY sr.created_at DESC"
    reqs = db.execute(query, params).fetchall()

    return render_template('admin_all_requests.html',
                           name=session.get('name'),
                           requests=reqs,
                           search=search,
                           status_filter=status_filter,
                           priority_filter=priority_filter)


@app.route('/raise-request')
def raise_request_page():
    if 'user_id' not in session:
        return render_template('login.html')
    if session.get('role') == 'admin':
        return render_template('admin_dashboard.html')
    return render_template('raise_request.html',
                           name=session.get('name'),
                           role=session.get('role'))


@app.route('/my-requests')
def my_requests_page():
    if 'user_id' not in session:
        return render_template('login.html')

    sort = request.args.get('sort', 'desc')
    order = 'ASC' if sort == 'asc' else 'DESC'

    db = get_db()
    requests_list = db.execute(
        f'SELECT * FROM service_requests WHERE user_id = ? ORDER BY created_at {order}',
        (session['user_id'],)
    ).fetchall()

    return render_template('my_requests.html',
                           name=session.get('name'),
                           role=session.get('role'),
                           requests=requests_list,
                           sort=sort)


@app.route('/request/<int:request_id>')
def request_detail_page(request_id):
    if 'user_id' not in session:
        return render_template('login.html')
    db = get_db()

    if session.get('role') == 'admin':
        r = db.execute(
            'SELECT sr.*, u.name as submitter, u.email as submitter_email FROM service_requests sr '
            'JOIN users u ON sr.user_id=u.id WHERE sr.id=?', (request_id,)
        ).fetchone()
        if not r:
            return render_template('login.html')
        # Get feedback for this request
        feedback = db.execute(
            'SELECT f.*, u.name as user_name FROM feedback f JOIN users u ON f.user_id=u.id WHERE f.request_id=?',
            (request_id,)
        ).fetchall()
        return render_template('admin_request_detail.html',
                               r=r,
                               name=session.get('name'),
                               role=session.get('role'),
                               feedback=feedback)
    else:
        r = db.execute(
            'SELECT * FROM service_requests WHERE id = ? AND user_id = ?',
            (request_id, session['user_id'])
        ).fetchone()
        if not r:
            return render_template('my_requests.html',
                                   name=session.get('name'),
                                   role=session.get('role'),
                                   requests=[], sort='desc')
        # Check if user already submitted feedback
        existing_feedback = db.execute(
            'SELECT * FROM feedback WHERE request_id=? AND user_id=?',
            (request_id, session['user_id'])
        ).fetchone()
        return render_template('request_detail.html',
                               r=r,
                               name=session.get('name'),
                               role=session.get('role'),
                               existing_feedback=existing_feedback)


# ── Feedback page ─────────────────────────────────────────────────────────────

@app.route('/feedback')
def feedback_page():
    if 'user_id' not in session:
        return render_template('login.html')
    db = get_db()
    # Only show resolved requests for the user to give feedback on
    resolved_reqs = db.execute(
        "SELECT sr.*, "
        "(SELECT id FROM feedback WHERE request_id=sr.id AND user_id=?) as has_feedback "
        "FROM service_requests sr WHERE sr.user_id=? AND sr.status='Resolved' ORDER BY sr.updated_at DESC",
        (session['user_id'], session['user_id'])
    ).fetchall()
    return render_template('feedback.html',
                           name=session.get('name'),
                           role=session.get('role'),
                           resolved_reqs=resolved_reqs)


# ── Reports page ──────────────────────────────────────────────────────────────

@app.route('/admin/reports')
def admin_reports():
    if 'user_id' not in session or session.get('role') != 'admin':
        return render_template('login.html')
    db = get_db()

    total      = db.execute('SELECT COUNT(*) FROM service_requests').fetchone()[0]
    resolved   = db.execute("SELECT COUNT(*) FROM service_requests WHERE status='Resolved'").fetchone()[0]
    pending    = db.execute("SELECT COUNT(*) FROM service_requests WHERE status='Pending'").fetchone()[0]
    inprogress = db.execute("SELECT COUNT(*) FROM service_requests WHERE status='In Progress'").fetchone()[0]
    rejected   = db.execute("SELECT COUNT(*) FROM service_requests WHERE status='Rejected'").fetchone()[0]
    high_pri   = db.execute("SELECT COUNT(*) FROM service_requests WHERE priority='High'").fetchone()[0]

    category_stats = db.execute(
        "SELECT category, COUNT(*) as cnt, "
        "SUM(CASE WHEN status='Resolved' THEN 1 ELSE 0 END) as resolved_cnt "
        "FROM service_requests GROUP BY category ORDER BY cnt DESC"
    ).fetchall()

    location_stats = db.execute(
        "SELECT location, COUNT(*) as cnt FROM service_requests GROUP BY location ORDER BY cnt DESC LIMIT 8"
    ).fetchall()

    monthly_stats = db.execute(
        "SELECT strftime('%Y-%m', created_at) as month, COUNT(*) as cnt, "
        "SUM(CASE WHEN status='Resolved' THEN 1 ELSE 0 END) as resolved_cnt "
        "FROM service_requests GROUP BY month ORDER BY month DESC LIMIT 6"
    ).fetchall()

    avg_rating = db.execute("SELECT AVG(rating) FROM feedback").fetchone()[0]
    total_feedback = db.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
    star_rows = db.execute(
        "SELECT rating, COUNT(*) as cnt FROM feedback GROUP BY rating"
    ).fetchall()
    star_counts = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    for row in star_rows:
        star_counts[row['rating']] = row['cnt']

    # Resolution rate by category
    return render_template('admin_reports.html',
                           name=session.get('name'),
                           total=total,
                           resolved=resolved,
                           pending=pending,
                           inprogress=inprogress,
                           rejected=rejected,
                           high_pri=high_pri,
                           category_stats=category_stats,
                           location_stats=location_stats,
                           monthly_stats=monthly_stats,
                           avg_rating=round(avg_rating, 1) if avg_rating else 0,
                           total_feedback=total_feedback,
                           star_counts=star_counts,
                           resolution_rate=round((resolved/total*100) if total else 0, 1))
                           


# ── Notifications page ────────────────────────────────────────────────────────

@app.route('/notifications')
def notifications_page():
    if 'user_id' not in session:
        return render_template('login.html')
    db = get_db()
    uid = session['user_id']
    notifs = db.execute(
        'SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 50',
        (uid,)
    ).fetchall()
    return render_template('notifications.html',
                           name=session.get('name'),
                           role=session.get('role'),
                           notifs=notifs)


# ── Admin Feedback page ───────────────────────────────────────────────────────

@app.route('/admin/feedback')
def admin_feedback_page():
    if 'user_id' not in session or session.get('role') != 'admin':
        return render_template('login.html')
    db = get_db()
    feedbacks = db.execute(
        "SELECT f.*, u.name as user_name, u.email as user_email, "
        "sr.subject as req_subject, sr.category as req_category, sr.location as req_location "
        "FROM feedback f "
        "JOIN users u ON f.user_id=u.id "
        "JOIN service_requests sr ON f.request_id=sr.id "
        "ORDER BY f.created_at DESC"
    ).fetchall()
    avg_rating = db.execute("SELECT AVG(rating) FROM feedback").fetchone()[0]
    total_feedback = db.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
    return render_template('admin_feedback.html',
                           name=session.get('name'),
                           feedbacks=feedbacks,
                           avg_rating=round(avg_rating, 1) if avg_rating else None,
                           total_feedback=total_feedback)


# ── API routes ────────────────────────────────────────────────────────────────

@app.route('/api/signup', methods=['POST'])
def api_signup():
    data = request.get_json()
    name     = (data.get('name')     or '').strip()
    email    = (data.get('email')    or '').strip().lower()
    user_id  = (data.get('user_id')  or '').strip()
    password = (data.get('password') or '')
    role     = data.get('role', 'student')

    if not all([name, email, user_id, password]):
        return jsonify({'ok': False, 'error': 'All fields are required.'}), 400
    if not is_valid_email(email):
        return jsonify({'ok': False, 'error': 'Invalid email address.'}), 400
    if len(password) < 6:
        return jsonify({'ok': False, 'error': 'Password must be at least 6 characters.'}), 400
    if role not in ('student', 'admin', 'faculty'):
        return jsonify({'ok': False, 'error': 'Invalid role.'}), 400

    db = get_db()
    existing = db.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone()
    if existing:
        return jsonify({'ok': False, 'error': 'An account with this email already exists.'}), 409

    db.execute(
        'INSERT INTO users (name, email, campus_id, password_hash, role) VALUES (?, ?, ?, ?, ?)',
        (name, email, user_id, hash_password(password), role)
    )
    db.commit()
    return jsonify({'ok': True, 'message': 'Account created successfully!'})


@app.route('/api/login', methods=['POST'])
def api_login():
    data     = request.get_json()
    email    = (data.get('email')    or '').strip().lower()
    password = (data.get('password') or '')
    role     = data.get('role', 'student')

    if not email or not password:
        return jsonify({'ok': False, 'error': 'Email and password are required.'}), 400

    db   = get_db()
    user = db.execute(
        'SELECT * FROM users WHERE email = ? AND role = ?',
        (email, role)
    ).fetchone()

    if not user or user['password_hash'] != hash_password(password):
        return jsonify({'ok': False, 'error': 'Invalid email or password.'}), 401

    session['user_id'] = user['id']
    session['name']    = user['name']
    session['role']    = user['role']
    session['email']   = user['email']

    return jsonify({
        'ok':   True,
        'name': user['name'],
        'role': user['role'],
        'message': f"Welcome back, {user['name']}!"
    })


@app.route('/api/forgot', methods=['POST'])
def api_forgot():
    data  = request.get_json()
    email = (data.get('email') or '').strip().lower()

    if not email or not is_valid_email(email):
        return jsonify({'ok': False, 'error': 'Please enter a valid email address.'}), 400

    return jsonify({'ok': True, 'message': 'If that email exists, a reset link has been sent.'})


@app.route('/api/service-request', methods=['POST'])
def api_service_request():
    if 'user_id' not in session:
        return jsonify({'ok': False, 'error': 'Not authenticated.'}), 401
    if session.get('role') not in ('student', 'faculty'):
        return jsonify({'ok': False, 'error': 'Access denied.'}), 403

    data        = request.get_json()
    category    = (data.get('category')    or '').strip()
    location    = (data.get('location')    or '').strip()
    subject     = (data.get('subject')     or '').strip()
    description = (data.get('description') or '').strip()

    if not all([category, location, subject, description]):
        return jsonify({'ok': False, 'error': 'All fields are required.'}), 400

    db = get_db()
    dup_count = db.execute(
        "SELECT COUNT(*) FROM service_requests WHERE location=? AND subject=? AND status != 'Resolved'",
        (location, subject)
    ).fetchone()[0]
    priority = 'High' if dup_count >= 3 else 'Medium'

    db.execute(
        'INSERT INTO service_requests (user_id, category, location, subject, description, priority) VALUES (?, ?, ?, ?, ?, ?)',
        (session['user_id'], category, location, subject, description, priority)
    )
    db.commit()

    # If this new request pushes the group to exactly 3, upgrade all matching ones to High
    if priority == 'High':
        db.execute(
            "UPDATE service_requests SET priority='High', updated_at=CURRENT_TIMESTAMP "
            "WHERE location=? AND subject=? AND status != 'Resolved' AND priority != 'High'",
            (location, subject)
        )
        db.commit()

    return jsonify({'ok': True, 'message': 'Request submitted successfully!'})


@app.route('/api/admin/update-request/<int:request_id>', methods=['PATCH'])
def admin_update_request(request_id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return jsonify({'ok': False, 'error': 'Access denied.'}), 403

    data = request.get_json()
    db = get_db()

    fields = []
    values = []
    if 'status' in data:
        fields.append('status=?')
        values.append(data['status'])
    if 'priority' in data:
        fields.append('priority=?')
        values.append(data['priority'])
    if 'assigned_to' in data:
        fields.append('assigned_to=?')
        values.append(data['assigned_to'])

    if not fields:
        return jsonify({'ok': False, 'error': 'Nothing to update.'}), 400

    fields.append('updated_at=CURRENT_TIMESTAMP')
    values.append(request_id)

    # Fetch old status before update for notification
    old_row = db.execute('SELECT status, user_id, subject FROM service_requests WHERE id=?', (request_id,)).fetchone()

    db.execute(f"UPDATE service_requests SET {', '.join(fields)} WHERE id=?", values)
    db.commit()

    # Create notification if status changed
    if 'status' in data and old_row:
        new_status = data['status']
        old_status = old_row['status']
        if new_status != old_status:
            student_uid = old_row['user_id']
            subject = old_row['subject']
            req_label = f"REQ-{request_id:03d}"
            title = f"Status update on {req_label}"
            body = f'Your request "{subject[:50]}" was changed from {old_status} to {new_status}.'
            notif_type = 'resolve' if new_status == 'Resolved' else ('reject' if new_status == 'Rejected' else 'status')
            db.execute(
                'INSERT INTO notifications (user_id, request_id, title, body, type) VALUES (?, ?, ?, ?, ?)',
                (student_uid, request_id, title, body, notif_type)
            )
            db.commit()

    return jsonify({'ok': True})


@app.route('/api/my-requests', methods=['GET'])
def api_my_requests():
    if 'user_id' not in session:
        return jsonify({'ok': False, 'error': 'Not authenticated.'}), 401
    db = get_db()
    rows = db.execute(
        'SELECT * FROM service_requests WHERE user_id = ? ORDER BY created_at DESC',
        (session['user_id'],)
    ).fetchall()
    return jsonify({'ok': True, 'requests': [dict(r) for r in rows]})


@app.route('/api/admin/bulk-update', methods=['PATCH'])
def admin_bulk_update():
    """Assign status/assigned_to to multiple requests at once (grouped issues)."""
    if 'user_id' not in session or session.get('role') != 'admin':
        return jsonify({'ok': False, 'error': 'Access denied.'}), 403

    data = request.get_json()
    req_ids  = data.get('req_ids', [])   # list of ints
    status   = data.get('status', '').strip()
    assigned = data.get('assigned_to', '').strip()

    if not req_ids:
        return jsonify({'ok': False, 'error': 'No request IDs provided.'}), 400

    db = get_db()
    fields, values = [], []
    if status:
        fields.append('status=?')
        values.append(status)
    if assigned:
        fields.append('assigned_to=?')
        values.append(assigned)

    if not fields:
        return jsonify({'ok': False, 'error': 'Nothing to update.'}), 400

    fields.append('updated_at=CURRENT_TIMESTAMP')
    placeholders = ','.join('?' * len(req_ids))

    db.execute(
        f"UPDATE service_requests SET {', '.join(fields)} WHERE id IN ({placeholders})",
        values + req_ids
    )

    # Notify each affected student
    if status:
        for rid in req_ids:
            row = db.execute('SELECT user_id, subject, status FROM service_requests WHERE id=?', (rid,)).fetchone()
            if row:
                notif_type = 'resolve' if status == 'Resolved' else ('reject' if status == 'Rejected' else 'status')
                db.execute(
                    'INSERT INTO notifications (user_id, request_id, title, body, type) VALUES (?, ?, ?, ?, ?)',
                    (row['user_id'], rid,
                     f"Status update on REQ-{rid:03d}",
                     f'Your request "{row["subject"][:50]}" status changed to {status}.',
                     notif_type)
                )
    db.commit()
    return jsonify({'ok': True, 'updated': len(req_ids)})


@app.route('/api/delete-request/<int:request_id>', methods=['DELETE'])
def delete_request(request_id):
    if 'user_id' not in session:
        return jsonify({'ok': False}), 401

    db = get_db()
    if session.get('role') == 'admin':
        db.execute('DELETE FROM service_requests WHERE id=?', (request_id,))
    else:
        db.execute('DELETE FROM service_requests WHERE id=? AND user_id=?',
                   (request_id, session['user_id']))
    db.commit()
    return jsonify({'ok': True})


@app.route('/api/feedback', methods=['POST'])
def api_feedback():
    if 'user_id' not in session:
        return jsonify({'ok': False, 'error': 'Not authenticated.'}), 401

    data = request.get_json()
    request_id = data.get('request_id')
    rating     = data.get('rating')
    comment    = (data.get('comment') or '').strip()

    if not request_id or not rating:
        return jsonify({'ok': False, 'error': 'Request ID and rating are required.'}), 400

    if not (1 <= int(rating) <= 5):
        return jsonify({'ok': False, 'error': 'Rating must be 1-5.'}), 400

    db = get_db()
    # Verify this request belongs to user and is resolved
    r = db.execute(
        "SELECT id FROM service_requests WHERE id=? AND user_id=? AND status='Resolved'",
        (request_id, session['user_id'])
    ).fetchone()
    if not r:
        return jsonify({'ok': False, 'error': 'Request not found or not resolved.'}), 404

    # Check not already submitted
    existing = db.execute('SELECT id FROM feedback WHERE request_id=? AND user_id=?',
                          (request_id, session['user_id'])).fetchone()
    if existing:
        return jsonify({'ok': False, 'error': 'Feedback already submitted.'}), 409

    db.execute(
        'INSERT INTO feedback (request_id, user_id, rating, comment) VALUES (?, ?, ?, ?)',
        (request_id, session['user_id'], int(rating), comment)
    )
    db.commit()
    return jsonify({'ok': True, 'message': 'Feedback submitted! Thank you.'})


@app.route('/api/logout', methods=['POST'])
def api_logout():
    session.clear()
    return jsonify({'ok': True})


# ── Notifications API ─────────────────────────────────────────────────────────

@app.route('/api/notifications', methods=['GET'])
def api_notifications():
    if 'user_id' not in session:
        return jsonify({'ok': False, 'error': 'Not authenticated.'}), 401
    db = get_db()
    uid = session['user_id']
    rows = db.execute(
        'SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 30',
        (uid,)
    ).fetchall()
    notifs = []
    for r in rows:
        notifs.append({
            'id': r['id'],
            'request_id': r['request_id'],
            'title': r['title'],
            'body': r['body'],
            'type': r['type'],
            'read': bool(r['is_read']),
            'created_at': r['created_at'],
        })
    return jsonify({'ok': True, 'notifications': notifs})


@app.route('/api/notifications/<int:notif_id>/read', methods=['POST'])
def api_notif_mark_read(notif_id):
    if 'user_id' not in session:
        return jsonify({'ok': False}), 401
    db = get_db()
    db.execute('UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?',
               (notif_id, session['user_id']))
    db.commit()
    return jsonify({'ok': True})


@app.route('/api/notifications/mark-all-read', methods=['POST'])
def api_notif_mark_all_read():
    if 'user_id' not in session:
        return jsonify({'ok': False}), 401
    db = get_db()
    db.execute('UPDATE notifications SET is_read=1 WHERE user_id=?', (session['user_id'],))
    db.commit()
    return jsonify({'ok': True})


if __name__ == '__main__':
    app.run(debug=True, port=5000)
