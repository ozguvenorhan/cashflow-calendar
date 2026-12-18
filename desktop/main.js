// Electron shell: starts the bundled Python backend on a free local port, opens a window on it,
// and checks GitHub Releases for updates.
const { app, BrowserWindow, dialog, shell } = require('electron');
const { spawn } = require('child_process');
const http = require('http');
const net = require('net');
const path = require('path');

let backend = null;
let win = null;

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

function startBackend(port) {
  const env = {
    ...process.env,
    PLANNER_PORT: String(port),
    DATA_DIR: app.getPath('userData'),
  };
  if (app.isPackaged) {
    const exe = process.platform === 'win32' ? 'planner-backend.exe' : 'planner-backend';
    env.FRONTEND_DIR = path.join(process.resourcesPath, 'web');
    backend = spawn(path.join(process.resourcesPath, 'backend', exe), [], { env });
  } else {
    // Development: run from the repo (needs backend/.venv and `ng build` done in frontend/).
    const root = path.join(__dirname, '..');
    env.FRONTEND_DIR = path.join(root, 'frontend', 'dist', 'frontend', 'browser');
    backend = spawn(path.join(root, 'backend', '.venv', 'bin', 'python'), ['desktop_main.py'], {
      cwd: path.join(root, 'backend'),
      env,
    });
  }
  backend.stdout.on('data', (d) => console.log(`[backend] ${d}`));
  backend.stderr.on('data', (d) => console.error(`[backend] ${d}`));
  backend.on('exit', (code) => {
    backend = null;
    if (!app.isQuitting && code !== 0) {
      dialog.showErrorBox('Cashflow Calendar', 'The planner service stopped unexpectedly. Please restart the app.');
      app.quit();
    }
  });
}

function waitForBackend(port, tries = 120) {
  return new Promise((resolve, reject) => {
    const attempt = (left) => {
      http
        .get({ host: '127.0.0.1', port, path: '/api/health' }, (res) => {
          res.resume();
          res.statusCode === 200 ? resolve() : retry(left);
        })
        .on('error', () => retry(left));
    };
    const retry = (left) => (left <= 0 ? reject(new Error('backend did not start')) : setTimeout(() => attempt(left - 1), 250));
    attempt(tries);
  });
}

async function createWindow() {
  const port = await freePort();
  startBackend(port);
  try {
    await waitForBackend(port);
  } catch (err) {
    dialog.showErrorBox('Cashflow Calendar', 'The planner service did not start.');
    return app.quit();
  }
  win = new BrowserWindow({ width: 1280, height: 860, title: 'Cashflow Calendar', webPreferences: { contextIsolation: true } });
  win.setMenuBarVisibility(false);
  const origin = `http://127.0.0.1:${port}`;
  // Links to other sites open in the normal browser, not inside the app.
  win.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (e, url) => {
    if (!url.startsWith(origin)) {
      e.preventDefault();
      shell.openExternal(url);
    }
  });
  await win.loadURL(origin);
}

function checkForUpdates() {
  if (!app.isPackaged) return;
  const { autoUpdater } = require('electron-updater');
  autoUpdater.on('error', (err) => console.error('update check failed', err));
  autoUpdater.checkForUpdatesAndNotify().catch((err) => console.error('update check failed', err));
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });
  app.whenReady().then(() => {
    createWindow();
    checkForUpdates();
  });
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', () => {
    app.isQuitting = true;
    if (backend) backend.kill();
  });
}
