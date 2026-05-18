async function loadModels(){
  const base = '/static/models';
  await faceapi.nets.tinyFaceDetector.loadFromUri(base);
  await faceapi.nets.faceLandmark68Net.loadFromUri(base);
  await faceapi.nets.faceRecognitionNet.loadFromUri(base);
}

async function startVideo(videoEl){
  try{
    if(!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia){
      const err = new Error('getUserMedia not supported in this browser');
      showCameraError(err);
      throw err;
    }
    videoEl.playsInline = true;
    videoEl.muted = true;
    videoEl.autoplay = true;
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } },
      audio: false
    });
    videoEl.srcObject = stream;
    return new Promise((res, reject)=> {
      const done = async () => {
        try{
          await videoEl.play();
          res();
        }catch(playErr){
          showCameraError(playErr);
          reject(playErr);
        }
      };
      videoEl.onloadedmetadata = done;
      videoEl.oncanplay = done;
      setTimeout(done, 200);
    });
  }catch(e){
    console.error('camera error',e);
    showCameraError(e);
    throw e;
  }
}

async function stopVideo(videoEl){
  try{
    const stream = videoEl.srcObject;
    if(stream){
      const tracks = stream.getTracks();
      tracks.forEach(t=>t.stop());
      videoEl.srcObject = null;
    }
  }catch(e){ console.warn('stopVideo', e); }
}

// Helper to start camera and update status element
async function openCamera(videoSelector, statusSelector){
  const video = document.querySelector(videoSelector);
  const status = statusSelector ? document.querySelector(statusSelector) : null;
  try{
    await startVideo(video);
    if(status) status.textContent = 'Camera started';
    return true;
  }catch(e){
    if(status) status.textContent = 'Camera error: ' + (e.message || e);
    return false;
  }
}

function closeCamera(videoSelector, statusSelector){
  const video = document.querySelector(videoSelector);
  const status = statusSelector ? document.querySelector(statusSelector) : null;
  try{
    stopVideo(video);
    if(status) status.textContent = 'Camera stopped';
  }catch(e){ if(status) status.textContent = 'Error stopping camera'; }
}

async function getDescriptorFromVideo(videoEl){
  try{
    const detection = await faceapi.detectSingleFace(videoEl, new faceapi.TinyFaceDetectorOptions()).withFaceLandmarks().withFaceDescriptor();
    if(!detection) return null;
    return Array.from(detection.descriptor);
  }catch(e){
    console.error('descriptor error', e);
    showCameraError(e);
    return null;
  }
}

function showCameraError(e){
  const msg = e && e.message ? e.message : String(e);
  const statusEl = document.getElementById('status');
  const logEl = document.getElementById('log');
  if(statusEl) statusEl.textContent = 'Camera error: ' + msg + ' — check browser permissions and Windows privacy settings.';
  else if(logEl){
    const el = document.createElement('div');
    el.textContent = 'Camera error: ' + msg;
    logEl.prepend(el);
  } else {
    alert('Camera error: ' + msg + '\nCheck browser permissions and Windows privacy settings.');
  }
}

// Utility to resize overlay to match video element if canvas dims are zero
function ensureOverlaySize(videoEl, overlayEl){
  try{
    const w = videoEl.videoWidth || videoEl.width || 640;
    const h = videoEl.videoHeight || videoEl.height || 480;
    if(overlayEl.width !== w || overlayEl.height !== h){
      overlayEl.width = w;
      overlayEl.height = h;
    }
  }catch(e){ console.warn('ensureOverlaySize', e); }
}
