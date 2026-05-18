import os
import requests
import json

BASE_RAW = 'https://raw.githubusercontent.com/justadudewhohacks/face-api.js/master/weights'
MODELS = [
    'tiny_face_detector_model-weights_manifest.json',
    'face_landmark_68_model-weights_manifest.json',
    'face_recognition_model-weights_manifest.json'
]

out_dir = os.path.join('static', 'models')
os.makedirs(out_dir, exist_ok=True)

for m in MODELS:
    url = f"{BASE_RAW}/{m}"
    print('Downloading manifest', url)
    r = requests.get(url)
    if r.status_code != 200:
        print('Failed to download', url)
        continue
    manifest = r.json()
    # write manifest
    with open(os.path.join(out_dir, m), 'w', encoding='utf-8') as f:
        json.dump(manifest, f)
    # manifest may be a dict or a list of dicts
    manifests = manifest if isinstance(manifest, list) else [manifest]
    # download the referenced weight files
    for man in manifests:
        weights = man.get('weights', []) if isinstance(man, dict) else []
        for w in weights:
            paths = w.get('paths', [])
            for p in paths:
                fname = p
                # Some manifests include relative paths; take basename
                fname = os.path.basename(fname)
                file_url = f"{BASE_RAW}/{fname}"
                out_path = os.path.join(out_dir, fname)
                if os.path.exists(out_path):
                    print('Already have', fname)
                    continue
                print('Downloading', file_url)
                rr = requests.get(file_url, stream=True)
                if rr.status_code == 200:
                    with open(out_path, 'wb') as out_f:
                        for chunk in rr.iter_content(chunk_size=8192):
                            out_f.write(chunk)
                else:
                    print('Failed to download', file_url, rr.status_code)

print('Done. Models saved in', out_dir)
