from flask import Flask, render_template, request, jsonify
from flask_cors import CORS
import sqlite3
import json
import time

DB_PATH = 'data.db'

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS students (
        id INTEGER PRIMARY KEY,
        name TEXT UNIQUE,
        descriptor TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS attendance (
        id INTEGER PRIMARY KEY,
        student_id INTEGER,
        name TEXT,
        timestamp INTEGER
    )''')
    conn.commit()
    conn.close()

app = Flask(__name__, static_folder='static', template_folder='templates')
CORS(app)
init_db()


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/register')
def register():
    return render_template('register.html')


@app.route('/attendance')
def attendance():
    return render_template('attendance.html')


@app.route('/api/students', methods=['GET'])
def get_students():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('SELECT id,name,descriptor FROM students')
    rows = c.fetchall()
    students = []
    for r in rows:
        try:
            desc = json.loads(r[2])
        except Exception:
            desc = None
        students.append({'id': r[0], 'name': r[1], 'descriptor': desc})
    conn.close()
    return jsonify(students)


@app.route('/api/register', methods=['POST'])
def api_register():
    data = request.get_json()
    name = data.get('name')
    descriptor = data.get('descriptor')
    if not name or not descriptor:
        return jsonify({'error': 'invalid payload'}), 400
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('INSERT OR REPLACE INTO students (name,descriptor) VALUES (?,?)', (name, json.dumps(descriptor)))
    conn.commit()
    conn.close()
    return jsonify({'status': 'ok'})


@app.route('/api/attendance', methods=['POST'])
def api_attendance():
    data = request.get_json()
    name = data.get('name')
    ts = int(time.time())
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('SELECT id FROM students WHERE name=?', (name,))
    row = c.fetchone()
    student_id = row[0] if row else None
    c.execute('INSERT INTO attendance (student_id,name,timestamp) VALUES (?,?,?)', (student_id, name, ts))
    conn.commit()
    conn.close()
    return jsonify({'status': 'ok', 'timestamp': ts})


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
