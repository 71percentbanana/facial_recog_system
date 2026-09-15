/**
 * Facial Recognition Core Engine & HUD Renderer
 * Uses face-api.js with local model caching & Web Audio synthesizers
 */

let _audioCtx = null;
function getAudioContext() {
  if (!_audioCtx) {
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    if (AudioContext) _audioCtx = new AudioContext();
  }
  if (_audioCtx && _audioCtx.state === 'suspended') {
    _audioCtx.resume();
  }
  return _audioCtx;
}

// Sleek audio chime without needing external mp3 files
function playSound(type = 'success') {
  try {
    const ctx = getAudioContext();
    if (!ctx) return;
    const now = ctx.currentTime;

    if (type === 'success') {
      // Futuristic access-granted ascending tone
      const osc1 = ctx.createOscillator();
      const osc2 = ctx.createOscillator();
      const gain = ctx.createGain();

      osc1.type = 'sine';
      osc2.type = 'triangle';

      osc1.frequency.setValueAtTime(523.25, now); // C5
      osc1.frequency.exponentialRampToValueAtTime(783.99, now + 0.12); // G5

      osc2.frequency.setValueAtTime(659.25, now + 0.08); // E5
      osc2.frequency.exponentialRampToValueAtTime(1046.50, now + 0.22); // C6

      gain.gain.setValueAtTime(0.12, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.35);

      osc1.connect(gain);
      osc2.connect(gain);
      gain.connect(ctx.destination);

      osc1.start(now);
      osc2.start(now + 0.08);
      osc1.stop(now + 0.3);
      osc2.stop(now + 0.35);
    } else if (type === 'warning') {
      // Gentle warning double-tap
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sawtooth';
      osc.frequency.setValueAtTime(320, now);
      osc.frequency.setValueAtTime(280, now + 0.1);

      gain.gain.setValueAtTime(0.08, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.25);

      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.25);
    }
  } catch (err) {
    console.warn('Audio playback error:', err);
  }
}

// Load Face Detection & Recognition Neural Networks
let _modelsLoaded = false;
async function loadModels(onProgress) {
  if (_modelsLoaded) return true;

  const localBase = '/static/models';
  const cdnBase = 'https://raw.githubusercontent.com/justadudewhohacks/face-api.js/master/weights';

  async function tryLoadFrom(baseUri) {
    if (onProgress) onProgress('Loading neural models in parallel...');
    await Promise.all([
      faceapi.nets.tinyFaceDetector.loadFromUri(baseUri),
      faceapi.nets.faceLandmark68Net.loadFromUri(baseUri),
      faceapi.nets.faceRecognitionNet.loadFromUri(baseUri)
    ]);
  }


  try {
    await tryLoadFrom(localBase);
    _modelsLoaded = true;
    if (onProgress) onProgress('All recognition models loaded.');
    return true;
  } catch (localErr) {
    console.warn('Failed to load local models from', localBase, 'falling back to CDN:', localErr);
    if (onProgress) onProgress('Local model cache missing, loading from CDN...');
    try {
      await tryLoadFrom(cdnBase);
      _modelsLoaded = true;
      if (onProgress) onProgress('Models loaded from CDN.');
      return true;
    } catch (cdnErr) {
      console.error('Fatal: Failed to load models from both local and CDN:', cdnErr);
      if (onProgress) onProgress('Failed to load face recognition models.');
      throw cdnErr;
    }
  }
}

// Camera Management
async function startVideo(videoEl) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error('Webcam is not supported or permitted in this browser.');
  }
  videoEl.playsInline = true;
  videoEl.muted = true;
  videoEl.autoplay = true;

  const stream = await navigator.mediaDevices.getUserMedia({
    video: {
      facingMode: 'user',
      width: { ideal: 640 },
      height: { ideal: 480 }
    },
    audio: false
  });

  videoEl.srcObject = stream;
  return new Promise((resolve, reject) => {
    const onReady = async () => {
      try {
        await videoEl.play();
        resolve(stream);
      } catch (err) {
        reject(err);
      }
    };
    videoEl.onloadedmetadata = onReady;
    videoEl.oncanplay = onReady;
    setTimeout(onReady, 350);
  });
}

function stopVideo(videoEl) {
  if (videoEl && videoEl.srcObject) {
    const tracks = videoEl.srcObject.getTracks();
    tracks.forEach(track => track.stop());
    videoEl.srcObject = null;
  }
}

// Snapshot capture for attendance activity thumbnail or avatar
function captureVideoSnapshot(videoEl, maxWidth = 320) {
  try {
    const vw = videoEl.videoWidth || 640;
    const vh = videoEl.videoHeight || 480;
    const ratio = vh / vw;
    const w = Math.min(maxWidth, vw);
    const h = Math.round(w * ratio);

    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d');
    // Mirror snapshot to match natural selfie orientation
    ctx.translate(w, 0);
    ctx.scale(-1, 1);
    ctx.drawImage(videoEl, 0, 0, w, h);
    return canvas.toDataURL('image/jpeg', 0.85);
  } catch (err) {
    console.warn('Snapshot capture failed:', err);
    return null;
  }
}

// Multi-shot descriptor averaging for high-quality registration
async function captureAveragedDescriptor(videoEl, numSamples = 3, onSample = null) {
  const descriptors = [];
  const options = new faceapi.TinyFaceDetectorOptions({ inputSize: 224, scoreThreshold: 0.5 });


  for (let i = 0; i < numSamples; i++) {
    const detection = await faceapi
      .detectSingleFace(videoEl, options)
      .withFaceLandmarks()
      .withFaceDescriptor();

    if (detection && detection.descriptor) {
      descriptors.push(Array.from(detection.descriptor));
      if (onSample) onSample(descriptors.length, numSamples);
    }
    // Small pause between samples to capture subtle variation
    await new Promise(r => setTimeout(r, 250));
  }

  if (descriptors.length === 0) return null;

  // Compute element-wise average across the 128 dimensions
  const avg = new Float32Array(128);
  for (let i = 0; i < 128; i++) {
    let sum = 0;
    for (let s = 0; s < descriptors.length; s++) {
      sum += descriptors[s][i];
    }
    avg[i] = sum / descriptors.length;
  }

  // Normalize L2 norm
  let norm = 0;
  for (let i = 0; i < 128; i++) norm += avg[i] * avg[i];
  norm = Math.sqrt(norm);
  if (norm > 0) {
    for (let i = 0; i < 128; i++) avg[i] /= norm;
  }

  return Array.from(avg);
}

// High-tech Cyber HUD Renderer
function drawCyberHUD(canvas, videoEl, detections, matcher = null, options = {}) {
  const ctx = canvas.getContext('2d');
  const cw = canvas.width;
  const ch = canvas.height;
  ctx.clearRect(0, 0, cw, ch);

  if (!detections || detections.length === 0) return;

  const showLandmarks = options.showLandmarks !== false;

  detections.forEach(det => {
    const box = det.detection.box;
    let label = 'Unknown';
    let confidencePercent = 0;
    let isRecognized = false;

    if (matcher && det.descriptor) {
      const match = matcher.findBestMatch(det.descriptor);
      if (match.label !== 'unknown') {
        label = match.label;
        // Euclidean distance converted to a confidence %
        // Typical distance is 0.0 (identical) to 0.6 (threshold)
        const dist = match.distance;
        confidencePercent = Math.max(10, Math.min(99, Math.round((1 - (dist / 0.65)) * 100)));
        isRecognized = true;
      }
    }

    const primaryColor = isRecognized ? '#10b981' : (label === 'Unknown' ? '#f43f5e' : '#06b6d4');
    const glowColor = isRecognized ? 'rgba(16, 185, 129, 0.4)' : 'rgba(244, 63, 94, 0.35)';

    // 1. Draw futuristic corner brackets
    const x = box.x;
    const y = box.y;
    const w = box.width;
    const h = box.height;
    const cornerSize = Math.min(22, w * 0.25);

    ctx.save();
    ctx.strokeStyle = primaryColor;
    ctx.lineWidth = 3;
    ctx.shadowColor = glowColor;
    ctx.shadowBlur = 10;

    // Top-Left Corner
    ctx.beginPath();
    ctx.moveTo(x, y + cornerSize);
    ctx.lineTo(x, y);
    ctx.lineTo(x + cornerSize, y);
    ctx.stroke();

    // Top-Right Corner
    ctx.beginPath();
    ctx.moveTo(x + w - cornerSize, y);
    ctx.lineTo(x + w, y);
    ctx.lineTo(x + w, y + cornerSize);
    ctx.stroke();

    // Bottom-Left Corner
    ctx.beginPath();
    ctx.moveTo(x, y + h - cornerSize);
    ctx.lineTo(x, y + h);
    ctx.lineTo(x + cornerSize, y + h);
    ctx.stroke();

    // Bottom-Right Corner
    ctx.beginPath();
    ctx.moveTo(x + w - cornerSize, y + h);
    ctx.lineTo(x + w, y + h);
    ctx.lineTo(x + w, y + h - cornerSize);
    ctx.stroke();

    // Subtle center crosshairs
    const cx = x + w / 2;
    const cy = y + h / 2;
    ctx.lineWidth = 1;
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.25)';
    ctx.beginPath();
    ctx.moveTo(cx - 8, cy); ctx.lineTo(cx + 8, cy);
    ctx.moveTo(cx, cy - 8); ctx.lineTo(cx, cy + 8);
    ctx.stroke();

    // 2. Draw HUD Info Badge Header
    const tagText = isRecognized ? `${label} (${confidencePercent}%)` : 'Unknown Face';
    ctx.font = '600 13px "Outfit", sans-serif';
    const tagWidth = ctx.measureText(tagText).width + 20;
    const tagHeight = 24;
    const tagX = Math.max(10, Math.min(cw - tagWidth - 10, x + (w - tagWidth) / 2));
    const tagY = Math.max(10, y - tagHeight - 8);

    // Pill background
    ctx.fillStyle = 'rgba(6, 9, 19, 0.88)';
    ctx.beginPath();
    ctx.roundRect ? ctx.roundRect(tagX, tagY, tagWidth, tagHeight, 12) : ctx.rect(tagX, tagY, tagWidth, tagHeight);
    ctx.fill();

    ctx.strokeStyle = primaryColor;
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Pill text
    ctx.fillStyle = primaryColor;
    ctx.fillText(tagText, tagX + 10, tagY + 16);

    // 3. Optional 68-Point Landmark Mesh
    if (showLandmarks && det.landmarks) {
      const positions = det.landmarks.positions;
      ctx.fillStyle = isRecognized ? 'rgba(52, 211, 153, 0.65)' : 'rgba(6, 182, 212, 0.6)';
      positions.forEach(pt => {
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 1.8, 0, 2 * Math.PI);
        ctx.fill();
      });
    }

    ctx.restore();
  });
}
