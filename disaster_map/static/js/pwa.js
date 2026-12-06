// Registers the service worker, shows the "Install App" button and the offline banner.
// Loaded on every page from base.html.

// -------------------
// Service worker
// -------------------
// Needs HTTPS (or localhost): it won't register over plain http://<ip-address>.
if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js')
        .then(registration => console.log('Service worker registered, scope:', registration.scope))
        .catch(error => console.error('Service worker registration failed:', error));
    });
}

// -------------------
// Install button
// -------------------
// Chrome/Edge fire beforeinstallprompt when the site is installable; we keep the event and show our own button instead of the browser's mini-infobar.
let deferredInstallPrompt = null;
const installBtn = document.getElementById('install-app-btn');

window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    deferredInstallPrompt = event;
    installBtn.classList.remove('d-none');
});

installBtn.addEventListener('click', async () => {
    if (!deferredInstallPrompt) {
        return;
    }
    deferredInstallPrompt.prompt();
    const choice = await deferredInstallPrompt.userChoice;
    console.log('Install prompt result:', choice.outcome);
    deferredInstallPrompt = null;
    installBtn.classList.add('d-none');
});

window.addEventListener('appinstalled', () => {
    deferredInstallPrompt = null;
    installBtn.classList.add('d-none');
});

// -------------------
// Offline banner
// -------------------
const offlineBanner = document.getElementById('offline-banner');

function updateOnlineStatus() {
    if (navigator.onLine) {
        offlineBanner.classList.add('d-none');
    } else {
        offlineBanner.classList.remove('d-none');
    }
}

window.addEventListener('online', updateOnlineStatus);
window.addEventListener('offline', updateOnlineStatus);
updateOnlineStatus();