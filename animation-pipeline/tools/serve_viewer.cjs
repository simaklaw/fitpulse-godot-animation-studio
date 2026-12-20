'use strict';
// Local HTTP server for T7.45 HTML 3D Viewer (loopback only, never commits GLB).
const http = require('node:http');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '../..');
const OUT_DIR = process.env.FITPULSE_GLB_OUT || os.tmpdir();
const PORT = Number(process.env.VIEWER_PORT || 3456);

const LOCAL_GLBS = {
  '/local-preview/experimental-all18.glb': path.join(OUT_DIR, 'fitpulse_meshy_hands_female_all18.glb'),
  '/local-preview/experimental-exercises.glb': path.join(OUT_DIR, 'fitpulse_meshy_hands_female_exercises.glb'),
  '/local-preview/experimental.glb': path.join(OUT_DIR, 'fitpulse_meshy_hands_female.glb'),
};

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.glb': 'model/gltf-binary',
  '.png': 'image/png',
  '.md': 'text/markdown; charset=utf-8',
};

function sendFile(res, filePath) {
  fs.stat(filePath, (err, st) => {
    if (err || !st.isFile()) {
      res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8', 'Access-Control-Allow-Origin': '*' });
      res.end('Not found');
      return;
    }
    const ext = path.extname(filePath).toLowerCase();
    res.writeHead(200, {
      'Content-Type': MIME[ext] || 'application/octet-stream',
      'Content-Length': st.size,
      'Cache-Control': 'no-store',
      'Access-Control-Allow-Origin': '*',
    });
    fs.createReadStream(filePath).pipe(res);
  });
}

const server = http.createServer((req, res) => {
  const urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
  if (urlPath === '/' || urlPath === '/viewer' || urlPath === '/viewer/') {
    res.writeHead(302, { Location: '/docs/viewer/' });
    res.end();
    return;
  }
  if (urlPath === '/local-preview/status.json') {
    const payload = {
      exercises: fs.existsSync(LOCAL_GLBS['/local-preview/experimental-all18.glb'])
        ? '/local-preview/experimental-all18.glb'
        : (fs.existsSync(LOCAL_GLBS['/local-preview/experimental-exercises.glb']) ? '/local-preview/experimental-exercises.glb' : null),
      experimental: fs.existsSync(LOCAL_GLBS['/local-preview/experimental.glb']) ? '/local-preview/experimental.glb' : null,
    };
    const body = JSON.stringify(payload);
    res.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'Access-Control-Allow-Origin': '*' });
    res.end(body);
    return;
  }
  if (Object.prototype.hasOwnProperty.call(LOCAL_GLBS, urlPath)) {
    sendFile(res, LOCAL_GLBS[urlPath]);
    return;
  }
  let rel = urlPath.endsWith('/') ? urlPath + 'index.html' : urlPath;
  const resolved = path.resolve(ROOT, '.' + rel);
  if (!resolved.startsWith(ROOT + path.sep) && resolved !== ROOT) {
    res.writeHead(403);
    res.end('Forbidden');
    return;
  }
  sendFile(res, resolved);
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`FitPulse 3D Viewer ready: http://127.0.0.1:${PORT}/docs/viewer/`);
});
