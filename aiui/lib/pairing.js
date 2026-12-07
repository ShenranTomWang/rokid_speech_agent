import { request } from './http.js';
import { setPairedConnection } from './model.js';
import { write } from './state.js';

export async function scanSettings() {
    if (typeof BarcodeDetector !== 'function') {
        throw new Error('QR scanning is unavailable in this AIUI runtime.');
    }
    const camera = typeof wx !== 'undefined' && wx.media?.createCameraContext();
    if (!camera) {
        throw new Error('Camera is unavailable.');
    }
    const photo = await camera.takePhoto({ quality: 'high', mode: 'wide', enableSystemPreview: true });
    const image = new Blob([photo.data], { type: photo.mimeType });
    const codes = await new BarcodeDetector({ formats: ['qr_code'] }).detect(image);
    for (const entry of codes) {
        let url;
        try {
            url = new URL(entry.rawValue);
        } catch {
            continue;
        }
        const match = /^#rokid_pair=([A-Za-z0-9_-]{32})$/.exec(url.hash);
        if (!match || url.protocol !== 'https:' || url.username || url.password || url.search) {
            continue;
        }
        const base = url.origin + url.pathname.replace(/\/+$/, '');
        const { token, frontend } = await request(base, '/pair', '', { code: match[1] });
        if (typeof token !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(token)) {
            throw new Error('Invalid pairing response.');
        }
        write('paired_settings', { taskUrl: base, taskToken: token });
        setPairedConnection(token, frontend, base);
        return;
    }
    throw new Error('No Rokid settings QR found. Aim at the code and try again.');
}
