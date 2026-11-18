export function createCancellation() {
    const native = typeof AbortController === 'function' ? new AbortController() : null;
    return {
        aborted: false,
        signal: native?.signal,
        abort() {
            this.aborted = true;
            native?.abort();
        },
    };
}

export async function request(base, path, token, body, signal) {
    const url = new URL(base);
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) {
        throw new Error('Enter an HTTPS base URL without credentials, query, or fragment.');
    }

    const headers = {};
    if (token) {
        headers.Authorization = 'Bearer ' + token;
    }
    const options = { headers, redirect: 'error' };
    if (signal) {
        options.signal = signal;
    }
    if (body !== undefined) {
        options.method = 'POST';
        headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify(body);
    }
    const response = await fetch(base.replace(/\/+$/, '') + path, options);
    if (!response.ok) {
        throw new Error('Request failed (HTTP ' + response.status + ').');
    }
    return response.json();
}
