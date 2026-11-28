import config from '../config.js';

const prefix = 'rokid-speech-agent:';

const defaults = {
    modelProvider: 'rokid',
    modelUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
    modelKey: '',
    searchKey: '',
    taskUrl: '',
    taskToken: '',
};

export function read(key, fallback) {
    const value = localStorage.getItem(prefix + key);
    return value === null ? fallback : JSON.parse(value);
}

export function write(key, value) {
    localStorage.setItem(prefix + key, JSON.stringify(value));
}

export function loadSettings() {
    if (config.devPreview) {
        return { ...defaults, ...config, paired: false };
    }
    const paired = read('paired_settings', null);
    return { ...defaults, ...read('settings', {}), ...config, ...paired, paired: Boolean(paired) };
}
