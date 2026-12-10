import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const MODEL_URL = 'https://assiamahs.github.io/opengym3d/assets/push_up.glb';
const SOURCE_FPS = 30;
const $ = (id) => document.getElementById(id);
const stage = $('stage');
const loading = $('loading');
const status = $('status');
const statusText = $('status-text');

let renderer;
let scene;
let camera;
let controls;
let model;
let mixer;
let action;
let clip;
let playing = false;
let duration = 0;
let frameStep = 1 / SOURCE_FPS;
let initialCamera;
const clock = new THREE.Clock();

function setStatus(message, state = '') {
  statusText.textContent = message;
  status.className = 'source-state' + (state ? ' ' + state : '');
}

function formatTime(seconds) {
  const safe = Math.max(0, seconds || 0);
  const minutes = Math.floor(safe / 60);
  return minutes + ':' + (safe % 60).toFixed(2).padStart(5, '0');
}

function setPlaying(next) {
  playing = Boolean(next && action);
  if (action) action.paused = !playing;
  $('play').textContent = playing ? 'Ⅱ' : '▶';
  $('play').setAttribute('aria-label', playing ? 'Пауза' : 'Воспроизвести');
}

function updateReadout() {
  if (!action || !clip) return;
  const current = Math.min(duration, action.time);
  $('scrub').value = String(Math.round((current / duration) * 1000));
  $('time-current').textContent = formatTime(current);
  $('time-total').textContent = formatTime(duration);
  $('frame-readout').textContent = 'Кадр ' + (Math.round(current / frameStep) + 1);
}

function seek(seconds) {
  if (!action || !mixer || !clip) return;
  const t = THREE.MathUtils.clamp(seconds, 0, Math.max(0, duration - 0.0001));
  action.time = t;
  mixer.update(0);
  updateReadout();
}

function setCameraView(view) {
  if (!model || !controls || !camera) return;
  const box = new THREE.Box3().setFromObject(model);
  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());
  const radius = Math.max(size.length() * 0.5, 0.5);
  const distance = radius / Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5)) * 1.18;
  const directions = {
    front: new THREE.Vector3(0, 0.12, 1),
    side: new THREE.Vector3(1, 0.12, 0.18),
    'three-quarter': new THREE.Vector3(0.72, 0.2, 0.72),
    back: new THREE.Vector3(0, 0.12, -1)
  };
  if (view === 'reset') {
    camera.position.copy(initialCamera.position);
    controls.target.copy(initialCamera.target);
  } else {
    camera.position.copy(center).addScaledVector(directions[view].normalize(), distance);
    controls.target.copy(center);
  }
  controls.update();
  document.querySelectorAll('[data-view]').forEach((button) => {
    button.classList.toggle('active', button.dataset.view === view);
  });
}

function resize() {
  if (!renderer) return;
  const width = Math.max(1, stage.clientWidth);
  const height = Math.max(1, stage.clientHeight);
  renderer.setSize(width, height, false);
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
}

function animate() {
  if (mixer && playing) {
    mixer.update(Math.min(clock.getDelta(), 0.05));
    if (action && action.time >= duration) {
      action.time %= duration;
    }
    updateReadout();
  } else {
    clock.getDelta();
  }
  controls?.update();
  renderer?.render(scene, camera);
}

function enableControls() {
  ['play', 'step-back', 'step-forward', 'scrub', 'speed'].forEach((id) => {
    $(id).disabled = false;
  });
}

function bindControls() {
  $('play').addEventListener('click', () => setPlaying(!playing));
  $('step-back').addEventListener('click', () => {
    setPlaying(false);
    seek((action?.time || 0) - frameStep);
  });
  $('step-forward').addEventListener('click', () => {
    setPlaying(false);
    seek((action?.time || 0) + frameStep);
  });
  $('scrub').addEventListener('input', (event) => {
    setPlaying(false);
    seek((Number(event.currentTarget.value) / 1000) * duration);
  });
  $('speed').addEventListener('change', (event) => {
    if (action) action.timeScale = Number(event.currentTarget.value);
  });
  document.querySelectorAll('[data-view]').forEach((button) => {
    button.addEventListener('click', () => setCameraView(button.dataset.view));
  });
  window.addEventListener('keydown', (event) => {
    if (event.target instanceof HTMLElement && ['INPUT', 'SELECT', 'BUTTON'].includes(event.target.tagName)) return;
    if (event.code === 'Space') {
      event.preventDefault();
      setPlaying(!playing);
    } else if (event.code === 'ArrowLeft') {
      setPlaying(false);
      seek((action?.time || 0) - frameStep);
    } else if (event.code === 'ArrowRight') {
      setPlaying(false);
      seek((action?.time || 0) + frameStep);
    }
  });
}

async function loadModel() {
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    stage.insertBefore(renderer.domElement, loading);

    scene = new THREE.Scene();
    scene.background = new THREE.Color(0x151d18);
    scene.add(new THREE.HemisphereLight(0xe5f2e9, 0x39463d, 2.0));
    const key = new THREE.DirectionalLight(0xffffff, 2.4);
    key.position.set(3, 5, 4);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0xb8d8c2, 0.9);
    fill.position.set(-4, 2, -3);
    scene.add(fill);
    scene.add(new THREE.GridHelper(8, 32, 0x34483a, 0x26342b));

    camera = new THREE.PerspectiveCamera(38, 1, 0.01, 100);
    camera.position.set(2.4, 1.6, 3.4);
    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.075;
    controls.enablePan = false;
    controls.minDistance = 0.6;
    controls.maxDistance = 12;
    controls.target.set(0, 0.8, 0);
    initialCamera = { position: camera.position.clone(), target: controls.target.clone() };

    setStatus('Загружаем внешний GLB…');
    const gltf = await new GLTFLoader().loadAsync(MODEL_URL);
    model = gltf.scene;
    scene.add(model);

    const bounds = new THREE.Box3().setFromObject(model);
    if (bounds.isEmpty()) throw new Error('В GLB нет видимой геометрии персонажа.');
    const center = bounds.getCenter(new THREE.Vector3());
    const height = Math.max(bounds.getSize(new THREE.Vector3()).y, 0.1);
    model.position.y -= bounds.min.y;
    controls.target.set(center.x, height * 0.48, center.z);
    const distance = height * 2.2;
    camera.position.set(center.x + distance * 0.85, height * 0.85, center.z + distance);
    initialCamera = { position: camera.position.clone(), target: controls.target.clone() };
    controls.update();

    if (!gltf.animations.length) {
      throw new Error('Модель загружена, но встроенные анимационные клипы не найдены.');
    }
    mixer = new THREE.AnimationMixer(model);
    clip = gltf.animations.find((item) => /push.?up/i.test(item.name)) ||
      gltf.animations.reduce((longest, item) => item.duration > longest.duration ? item : longest);
    action = mixer.clipAction(clip);
    action.setLoop(THREE.LoopRepeat, Infinity);
    action.clampWhenFinished = false;
    duration = clip.duration;
    action.play();
    action.paused = true;
    action.time = 0;
    setPlaying(false);

    $('clip-name').textContent = 'Клип: ' + (clip.name || 'встроенная анимация');
    enableControls();
    bindControls();
    updateReadout();
    resize();
    window.addEventListener('resize', resize);
    renderer.setAnimationLoop(animate);
    loading.classList.add('hidden');
    setStatus('Модель и анимация загружены', 'ready');
  } catch (error) {
    console.error('FitPulse preview could not load the GLB:', error);
    loading.innerHTML = '<strong>Не удалось загрузить 3D-модель</strong><span>' +
      String(error?.message || error) +
      '</span><span>Проверьте подключение и попробуйте открыть страницу ещё раз.</span>';
    setStatus('Ошибка загрузки модели', 'error');
  }
}

loadModel();
