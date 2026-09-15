import os
import sqlite3
import json
import time
import datetime
import io
import csv
import base64
from flask import Flask, render_template, request, jsonify, Response, send_file
from flask_cors import CORS

DB_PATH = 'data.db'


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()

    # 1. Users table
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_code TEXT UNIQUE,
        name TEXT NOT NULL,
        email TEXT,
        department TEXT DEFAULT 'General',
        role TEXT DEFAULT 'Member',
        avatar TEXT,
        descriptor TEXT,
        created_at INTEGER,
        is_active INTEGER DEFAULT 1
    )''')

    # 2. Attendance table
    c.execute('''CREATE TABLE IF NOT EXISTS attendance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        user_code TEXT,
        name TEXT NOT NULL,
        department TEXT DEFAULT 'General',
        timestamp INTEGER NOT NULL,
        date_str TEXT NOT NULL,
        time_str TEXT NOT NULL,
        status TEXT DEFAULT 'ON_TIME',
        confidence REAL DEFAULT 0.0,
        snapshot TEXT
    )''')

    # Ensure all columns exist in attendance table (safe migration from legacy schema)
    c.execute("PRAGMA table_info(attendance)")
    existing_att_cols = [col['name'] for col in c.fetchall()]
    att_cols_to_add = [
        ('user_id', 'INTEGER'),
        ('user_code', 'TEXT'),
        ('department', 'TEXT DEFAULT "General"'),
        ('date_str', 'TEXT'),
        ('time_str', 'TEXT'),
        ('status', 'TEXT DEFAULT "ON_TIME"'),
        ('confidence', 'REAL DEFAULT 0.0'),
        ('snapshot', 'TEXT')
    ]
    for col_name, col_type in att_cols_to_add:
        if col_name not in existing_att_cols:
            c.execute(f"ALTER TABLE attendance ADD COLUMN {col_name} {col_type}")

    # Backfill missing date_str and time_str for legacy attendance records
    c.execute("SELECT id, timestamp, student_id FROM attendance WHERE date_str IS NULL")
    legacy_rows = c.fetchall()
    for row in legacy_rows:
        if row['timestamp']:
            dt = datetime.datetime.fromtimestamp(row['timestamp'])
            d_str = dt.strftime('%Y-%m-%d')
            t_str = dt.strftime('%H:%M:%S')
            c.execute("UPDATE attendance SET date_str = ?, time_str = ?, user_id = ? WHERE id = ?",
                      (d_str, t_str, row['student_id'] if 'student_id' in row.keys() else None, row['id']))

    # 3. Settings table
    c.execute('''CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')

    # Default settings
    default_settings = {
        'org_name': 'Nexus Biometrics & Attendance',
        'threshold': '0.55',
        'cooldown_seconds': '120',
        'work_start_time': '09:00',
        'late_threshold_time': '09:30',
        'enable_sound': 'true',
        'kiosk_theme': 'cyber_dark'
    }
    for k, v in default_settings.items():
        c.execute('INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)', (k, v))

    # Migration from legacy 'students' table if exists
    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='students'")
    if c.fetchone():
        c.execute("SELECT id, name, descriptor FROM students")
        old_students = c.fetchall()
        for row in old_students:
            s_name = row['name']
            s_desc = row['descriptor']
            user_code = f"MEM-{row['id']:04d}"
            c.execute("SELECT id FROM users WHERE name = ?", (s_name,))
            if not c.fetchone():
                c.execute('''INSERT INTO users (user_code, name, department, role, descriptor, created_at)
                             VALUES (?, ?, 'General', 'Member', ?, ?)''',
                          (user_code, s_name, s_desc, int(time.time())))

    # Add performance indexes
    c.execute('CREATE INDEX IF NOT EXISTS idx_attendance_date ON attendance(date_str)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_attendance_name_date ON attendance(name, date_str)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_attendance_ts ON attendance(timestamp)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_users_name ON users(name)')

    conn.commit()
    conn.close()


app = Flask(__name__, static_folder='static', template_folder='templates')
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 604800  # 7 days
CORS(app)
init_db()

@app.after_request
def add_cache_headers(response):
    if request.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'public, max-age=604800'
    return response


def get_setting(key, default_val=None):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key=?", (key,))
    row = c.fetchone()
    conn.close()
    return row['value'] if row else default_val

# ================= UI Routes =================

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/attendance')
def attendance():
    return render_template('attendance.html')

@app.route('/register')
def register():
    return render_template('register.html')

@app.route('/admin')
def admin_dashboard():
    return render_template('admin_dashboard.html')

@app.route('/admin/users')
def admin_users():
    return render_template('admin_users.html')

@app.route('/admin/logs')
def admin_logs():
    return render_template('admin_logs.html')

@app.route('/admin/settings')
def admin_settings():
    return render_template('admin_settings.html')


# ================= REST APIs =================

# Backward compatibility with original face-api script
@app.route('/api/students', methods=['GET'])
def get_students():
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT id, user_code, name, department, descriptor FROM users WHERE is_active = 1')
    rows = c.fetchall()
    students = []
    for r in rows:
        desc = None
        if r['descriptor']:
            try:
                desc = json.loads(r['descriptor'])
            except Exception:
                desc = None
        students.append({
            'id': r['id'],
            'user_code': r['user_code'],
            'name': r['name'],
            'department': r['department'],
            'descriptor': desc
        })
    conn.close()
    return jsonify(students)


# User Management APIs
@app.route('/api/users', methods=['GET'])
def api_get_users():
    include_descriptor = request.args.get('include_descriptor', 'false').lower() == 'true'
    department = request.args.get('department')
    search = request.args.get('search')

    query = 'SELECT id, user_code, name, email, department, role, avatar, created_at, is_active'
    if include_descriptor:
        query += ', descriptor'
    query += ' FROM users WHERE is_active = 1'
    params = []

    if department and department != 'All':
        query += ' AND department = ?'
        params.append(department)
    if search:
        query += ' AND (name LIKE ? OR user_code LIKE ? OR email LIKE ?)'
        wildcard = f"%{search}%"
        params.extend([wildcard, wildcard, wildcard])

    query += ' ORDER BY id DESC'

    conn = get_db()
    c = conn.cursor()
    c.execute(query, params)
    rows = c.fetchall()

    users = []
    for r in rows:
        u = dict(r)
        if include_descriptor and 'descriptor' in u:
            try:
                u['descriptor'] = json.loads(u['descriptor']) if u['descriptor'] else None
            except Exception:
                u['descriptor'] = None
        users.append(u)
    conn.close()
    return jsonify({'status': 'ok', 'users': users})


@app.route('/api/users/<int:user_id>', methods=['GET'])
def api_get_user(user_id):
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT id, user_code, name, email, department, role, avatar, created_at, is_active FROM users WHERE id=?', (user_id,))
    row = c.fetchone()
    conn.close()
    if not row:
        return jsonify({'error': 'User not found'}), 404
    return jsonify({'status': 'ok', 'user': dict(row)})


@app.route('/api/register', methods=['POST'])
@app.route('/api/users', methods=['POST'])
def api_create_user():
    data = request.get_json() or {}
    name = data.get('name', '').strip()
    descriptor = data.get('descriptor')
    email = data.get('email', '').strip()
    department = data.get('department', 'General').strip() or 'General'
    role = data.get('role', 'Member').strip() or 'Member'
    avatar = data.get('avatar')
    user_code = data.get('user_code', '').strip()

    if not name:
        return jsonify({'error': 'Name is required'}), 400
    if not descriptor:
        return jsonify({'error': 'Face descriptor is required'}), 400

    conn = get_db()
    c = conn.cursor()

    if not user_code:
        # Generate user code
        c.execute('SELECT MAX(id) FROM users')
        max_id = c.fetchone()[0] or 0
        user_code = f"USR-{(max_id + 1):04d}"
    else:
        # Check uniqueness
        c.execute('SELECT id FROM users WHERE user_code = ?', (user_code,))
        if c.fetchone():
            conn.close()
            return jsonify({'error': f'User Code {user_code} already exists'}), 409

    now_ts = int(time.time())
    desc_str = json.dumps(descriptor)

    try:
        c.execute('''INSERT INTO users (user_code, name, email, department, role, avatar, descriptor, created_at, is_active)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)''',
                  (user_code, name, email, department, role, avatar, desc_str, now_ts))
        new_id = c.lastrowid
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.close()
        return jsonify({'error': f'User with this name or code already exists: {str(e)}'}), 409

    conn.close()
    return jsonify({
        'status': 'ok',
        'message': f'User {name} successfully enrolled',
        'user': {
            'id': new_id,
            'user_code': user_code,
            'name': name,
            'department': department,
            'role': role
        }
    })


@app.route('/api/users/<int:user_id>', methods=['PUT'])
def api_update_user(user_id):
    data = request.get_json() or {}
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT id FROM users WHERE id=?', (user_id,))
    if not c.fetchone():
        conn.close()
        return jsonify({'error': 'User not found'}), 404

    fields = []
    values = []
    for k in ['name', 'user_code', 'email', 'department', 'role', 'avatar']:
        if k in data:
            fields.append(f"{k} = ?")
            values.append(data[k])
    if 'descriptor' in data and data['descriptor']:
        fields.append("descriptor = ?")
        values.append(json.dumps(data['descriptor']))

    if not fields:
        conn.close()
        return jsonify({'status': 'ok', 'message': 'No changes provided'})

    values.append(user_id)
    query = f"UPDATE users SET {', '.join(fields)} WHERE id = ?"
    try:
        c.execute(query, values)
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.close()
        return jsonify({'error': 'User code or name conflicts with existing user'}), 409

    conn.close()
    return jsonify({'status': 'ok', 'message': 'User updated successfully'})


@app.route('/api/users/<int:user_id>', methods=['DELETE'])
def api_delete_user(user_id):
    conn = get_db()
    c = conn.cursor()
    c.execute('DELETE FROM users WHERE id=?', (user_id,))
    c.execute('DELETE FROM attendance WHERE user_id=?', (user_id,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'ok', 'message': 'User and attendance history deleted'})


# Attendance APIs
@app.route('/api/attendance', methods=['GET'])
def api_get_attendance():
    date_str = request.args.get('date') # YYYY-MM-DD
    department = request.args.get('department')
    status = request.args.get('status')
    search = request.args.get('search')
    limit = int(request.args.get('limit', 100))

    query = '''SELECT a.id, a.user_id, a.user_code, a.name, a.department,
                      a.timestamp, a.date_str, a.time_str, a.status, a.confidence, a.snapshot,
                      u.role, u.avatar
               FROM attendance a
               LEFT JOIN users u ON a.user_id = u.id
               WHERE 1=1'''
    params = []

    if date_str:
        query += ' AND a.date_str = ?'
        params.append(date_str)
    if department and department != 'All':
        query += ' AND a.department = ?'
        params.append(department)
    if status and status != 'All':
        query += ' AND a.status = ?'
        params.append(status)
    if search:
        query += ' AND (a.name LIKE ? OR a.user_code LIKE ?)'
        wildcard = f"%{search}%"
        params.extend([wildcard, wildcard])

    query += ' ORDER BY a.timestamp DESC LIMIT ?'
    params.append(limit)

    conn = get_db()
    c = conn.cursor()
    c.execute(query, params)
    rows = c.fetchall()
    logs = [dict(r) for r in rows]
    conn.close()

    return jsonify({'status': 'ok', 'count': len(logs), 'attendance': logs})


@app.route('/api/attendance', methods=['POST'])
def api_record_attendance():
    data = request.get_json() or {}
    name = data.get('name', '').strip()
    user_code = data.get('user_code')
    confidence = float(data.get('confidence', 0.95))
    snapshot = data.get('snapshot') # optional base64 thumbnail

    if not name:
        return jsonify({'error': 'Name is required'}), 400

    conn = get_db()
    c = conn.cursor()

    # Look up user
    if user_code:
        c.execute('SELECT id, user_code, name, department FROM users WHERE user_code=?', (user_code,))
    else:
        c.execute('SELECT id, user_code, name, department FROM users WHERE name=?', (name,))
    user = c.fetchone()

    user_id = user['id'] if user else None
    u_code = user['user_code'] if user else (user_code or 'UNKNOWN')
    u_dept = user['department'] if user else 'General'

    # Check cooldown
    cooldown = int(get_setting('cooldown_seconds', '120'))
    now_dt = datetime.datetime.now()
    now_ts = int(now_dt.timestamp())
    today_date = now_dt.strftime('%Y-%m-%d')
    time_str = now_dt.strftime('%H:%M:%S')

    c.execute('''SELECT timestamp, time_str FROM attendance
                 WHERE name=? AND date_str=?
                 ORDER BY timestamp DESC LIMIT 1''', (name, today_date))
    last_log = c.fetchone()
    if last_log:
        last_ts = last_log['timestamp']
        if (now_ts - last_ts) < cooldown:
            conn.close()
            remaining = cooldown - (now_ts - last_ts)
            return jsonify({
                'status': 'cooldown',
                'message': f'{name} was already verified at {last_log["time_str"]}. Next scan allowed in {remaining}s.',
                'last_time': last_log['time_str'],
                'remaining_seconds': remaining
            }), 200

    # Determine status (ON_TIME or LATE)
    late_cutoff = get_setting('late_threshold_time', '09:30')
    current_hhmm = now_dt.strftime('%H:%M')
    status = 'LATE' if current_hhmm > late_cutoff else 'ON_TIME'

    c.execute('''INSERT INTO attendance (user_id, user_code, name, department, timestamp, date_str, time_str, status, confidence, snapshot)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
              (user_id, u_code, name, u_dept, now_ts, today_date, time_str, status, confidence, snapshot))
    new_id = c.lastrowid
    conn.commit()
    conn.close()

    return jsonify({
        'status': 'ok',
        'message': f'Attendance marked for {name}',
        'record': {
            'id': new_id,
            'user_id': user_id,
            'user_code': u_code,
            'name': name,
            'department': u_dept,
            'timestamp': now_ts,
            'date_str': today_date,
            'time_str': time_str,
            'status': status,
            'confidence': confidence,
            'snapshot': snapshot
        }
    })


@app.route('/api/attendance/manual', methods=['POST'])
def api_manual_attendance():
    data = request.get_json() or {}
    user_id = data.get('user_id')
    date_str = data.get('date', datetime.date.today().strftime('%Y-%m-%d'))
    time_str = data.get('time', datetime.datetime.now().strftime('%H:%M:%S'))
    status = data.get('status', 'ON_TIME')

    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT id, user_code, name, department FROM users WHERE id=?', (user_id,))
    user = c.fetchone()
    if not user:
        conn.close()
        return jsonify({'error': 'User not found'}), 404

    # Build timestamp from date and time
    try:
        dt = datetime.datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")
        ts = int(dt.timestamp())
    except Exception:
        ts = int(time.time())

    c.execute('''INSERT INTO attendance (user_id, user_code, name, department, timestamp, date_str, time_str, status, confidence, snapshot)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1.0, NULL)''',
              (user['id'], user['user_code'], user['name'], user['department'], ts, date_str, time_str, status))
    conn.commit()
    conn.close()
    return jsonify({'status': 'ok', 'message': f'Manual attendance added for {user["name"]}'})


@app.route('/api/attendance/<int:record_id>', methods=['DELETE'])
def api_delete_attendance(record_id):
    conn = get_db()
    c = conn.cursor()
    c.execute('DELETE FROM attendance WHERE id=?', (record_id,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'ok', 'message': 'Attendance record removed'})


@app.route('/api/attendance/export', methods=['GET'])
def api_export_attendance():
    date_str = request.args.get('date')
    department = request.args.get('department')

    query = '''SELECT a.id, a.user_code, a.name, a.department, a.date_str, a.time_str, a.status, a.confidence
               FROM attendance a WHERE 1=1'''
    params = []
    if date_str:
        query += ' AND a.date_str = ?'
        params.append(date_str)
    if department and department != 'All':
        query += ' AND a.department = ?'
        params.append(department)

    query += ' ORDER BY a.timestamp DESC'

    conn = get_db()
    c = conn.cursor()
    c.execute(query, params)
    rows = c.fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Record ID', 'User Code', 'Name', 'Department', 'Date', 'Time', 'Status', 'Confidence'])
    for r in rows:
        writer.writerow([
            r['id'],
            r['user_code'],
            r['name'],
            r['department'],
            r['date_str'],
            r['time_str'],
            r['status'],
            f"{int(r['confidence'] * 100)}%" if r['confidence'] else 'N/A'
        ])

    csv_data = output.getvalue()
    filename = f"attendance_report_{date_str or 'all'}_{int(time.time())}.csv"
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-disposition": f"attachment; filename={filename}"}
    )


# Dashboard Statistics API
@app.route('/api/stats', methods=['GET'])
def api_get_stats():
    conn = get_db()
    c = conn.cursor()

    today_date = datetime.date.today().strftime('%Y-%m-%d')

    # Total enrolled users
    c.execute('SELECT COUNT(*) FROM users WHERE is_active = 1')
    total_users = c.fetchone()[0]

    # Today's unique attendees
    c.execute('SELECT COUNT(DISTINCT user_id) FROM attendance WHERE date_str = ?', (today_date,))
    present_today = c.fetchone()[0]

    # Today's on-time vs late
    c.execute("SELECT COUNT(*) FROM attendance WHERE date_str = ? AND status = 'ON_TIME'", (today_date,))
    ontime_today = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM attendance WHERE date_str = ? AND status = 'LATE'", (today_date,))
    late_today = c.fetchone()[0]

    attendance_rate = round((present_today / total_users * 100), 1) if total_users > 0 else 0

    # Department breakdown of users
    c.execute('SELECT department, COUNT(*) as cnt FROM users WHERE is_active=1 GROUP BY department')
    dept_rows = c.fetchall()
    departments = {r['department']: r['cnt'] for r in dept_rows}

    # 7-day attendance trend
    trends = []
    for i in range(6, -1, -1):
        d = (datetime.date.today() - datetime.timedelta(days=i)).strftime('%Y-%m-%d')
        c.execute('SELECT COUNT(DISTINCT user_id) FROM attendance WHERE date_str = ?', (d,))
        cnt = c.fetchone()[0]
        trends.append({'date': d, 'count': cnt})

    # Hourly distribution for today
    hourly = [0] * 24
    c.execute('SELECT time_str FROM attendance WHERE date_str = ?', (today_date,))
    for row in c.fetchall():
        try:
            hour = int(row['time_str'].split(':')[0])
            if 0 <= hour < 24:
                hourly[hour] += 1
        except Exception:
            pass

    # Recent 6 check-ins
    c.execute('''SELECT a.id, a.user_code, a.name, a.department, a.time_str, a.status, a.confidence, a.snapshot, u.avatar
                 FROM attendance a
                 LEFT JOIN users u ON a.user_id = u.id
                 WHERE a.date_str = ?
                 ORDER BY a.timestamp DESC LIMIT 6''', (today_date,))
    recent_logs = [dict(r) for r in c.fetchall()]

    conn.close()

    return jsonify({
        'status': 'ok',
        'today_date': today_date,
        'total_users': total_users,
        'present_today': present_today,
        'ontime_today': ontime_today,
        'late_today': late_today,
        'attendance_rate': attendance_rate,
        'departments': departments,
        'trends': trends,
        'hourly': hourly,
        'recent_logs': recent_logs
    })


# Settings APIs
@app.route('/api/settings', methods=['GET'])
def api_get_settings():
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT key, value FROM settings')
    rows = c.fetchall()
    settings = {r['key']: r['value'] for r in rows}
    conn.close()
    return jsonify({'status': 'ok', 'settings': settings})


@app.route('/api/settings', methods=['POST'])
def api_save_settings():
    data = request.get_json() or {}
    conn = get_db()
    c = conn.cursor()
    for k, v in data.items():
        c.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)', (k, str(v)))
    conn.commit()
    conn.close()
    return jsonify({'status': 'ok', 'message': 'Settings saved successfully'})


# Server-side Face Detection Endpoint (using Python's face_recognition)
@app.route('/api/detect_server', methods=['POST'])
def api_detect_server():
    try:
        import face_recognition
        import numpy as np
        from PIL import Image
    except Exception as import_err:
        return jsonify({'error': f'Server-side face_recognition not available: {import_err}'}), 503

    data = request.get_json() or {}
    image_b64 = data.get('image')

    if not image_b64:
        return jsonify({'error': 'No image provided'}), 400

    try:
        # Strip data:image/...;base64, header if present
        if ',' in image_b64:
            image_b64 = image_b64.split(',', 1)[1]
        img_bytes = base64.b64decode(image_b64)
        image = Image.open(io.BytesIO(img_bytes)).convert('RGB')
        img_np = np.array(image)

        # Detect face locations & encodings
        locations = face_recognition.face_locations(img_np)
        if not locations:
            return jsonify({'found': False, 'message': 'No face detected in image'}), 200

        encodings = face_recognition.face_encodings(img_np, locations)
        if not encodings:
            return jsonify({'found': False, 'message': 'Could not extract face descriptor'}), 200

        # Convert numpy array to standard float list
        descriptor = encodings[0].tolist()
        top, right, bottom, left = locations[0]

        return jsonify({
            'found': True,
            'descriptor': descriptor,
            'box': {'top': top, 'right': right, 'bottom': bottom, 'left': left}
        })
    except Exception as e:
        return jsonify({'error': f'Face processing error: {str(e)}'}), 500


def run_app():
    port = int(os.environ.get('PORT', 5000))
    try:
        import socket
        from werkzeug.serving import make_server
        # Dual-stack IPv6/IPv4 server on Windows to eliminate 2-second localhost DNS penalty
        s = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        s.bind(('::', port))
        s.listen(128)
        server = make_server('::', port, app, fd=s.fileno(), threaded=True)
        print(f" * Dual-stack ultra-fast server active on port {port}")
        print(f" * Running on http://127.0.0.1:{port} and http://localhost:{port}")
        server.serve_forever()
    except Exception as e:
        print("Dual-stack fallback to standard app.run:", e)
        app.run(debug=True, host='0.0.0.0', port=port, threaded=True)


if __name__ == '__main__':
    run_app()


