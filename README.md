# Facial Recognition Attendance — Browser Deployable

This project is a browser-based facial recognition attendance demonstration using `face-api.js` in the browser and a minimal Flask backend to store registrations and attendance logs.

Quick start

1. Create a Python environment and install dependencies:

```bash
python -m venv venv
venv\Scripts\activate
python -m pip install -r requirements.txt
```

2. Download `face-api.js` model weights and place them into `static/models`.
   Recommended source: https://github.com/justadudewhohacks/face-api.js/tree/master/weights

3. Run the app:

```bash
python app.py
```

4. Open http://localhost:5000 in your browser. Use the "Register Face" page to add users, then use "Start Attendance" to mark presence in real-time.

Notes

- Model files must be available under `static/models` (weights for tiny_face_detector, face_landmark_68, face_recognition).
- This is a demo intended for local use and further polish before production deployment (security, HTTPS, larger models, dataset persistence, etc.).
