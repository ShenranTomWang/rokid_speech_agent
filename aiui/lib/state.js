const prefix = 'rokid-speech-agent:';

export const fields = [
    { key: 'modelUrl', label: 'Model API base URL', initial: 'https://api.openai.com/v1' },
    { key: 'model', label: 'Frontend model', initial: 'gpt-4o-mini' },
    { key: 'modelKey', label: 'API key or proxy token', initial: '', secret: true },
    { key: 'searchKey', label: 'Brave Search API key', initial: '', secret: true },
    { key: 'taskUrl', label: 'Task server HTTPS URL', initial: '' },
    { key: 'taskToken', label: 'Task server token', initial: '', secret: true },
];

export function read(key, fallback) {
    const value = localStorage.getItem(prefix + key);
    return value === null ? fallback : JSON.parse(value);
}

export function write(key, value) {
    localStorage.setItem(prefix + key, JSON.stringify(value));
}

export function loadSettings() {
    const defaults = Object.fromEntries(fields.map(field => [field.key, field.initial]));
    return { ...defaults, ...read('settings', {}) };
}
