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

function requestStream(url, options) {
    return new Promise((resolve, reject) => {
        let task;
        let controller;
        let streaming = false;
        let closed = false;
        const abort = () => task.abort();
        const close = () => {
            closed = true;
            options.signal?.removeEventListener('abort', abort);
        };
        const stream = new ReadableStream({
            start(writer) {
                controller = writer;
            },
            cancel() {
                if (!closed) {
                    close();
                    abort();
                }
            },
        });
        task = wx.request({
            url,
            method: options.method,
            header: options.headers,
            data: options.body,
            dataType: 'text',
            responseType: 'text',
            timeout: 300000,
            success(result) {
                if (!closed) {
                    close();
                    if (streaming) {
                        controller.close();
                    } else {
                        resolve(new Response(result.data, { status: result.statusCode, headers: result.header }));
                    }
                }
            },
            fail(error) {
                if (!closed) {
                    close();
                    const reason = new Error(error.errMsg || 'Model request failed.');
                    if (streaming) {
                        controller.error(reason);
                    } else {
                        reject(reason);
                    }
                }
            },
        });
        task.onHeadersReceived(values => {
            const headers = new Headers(values);
            if (!closed && headers.get('content-type')?.includes('text/event-stream')) {
                streaming = true;
                resolve({ ok: true, headers, body: stream });
            }
        });
        task.onChunkReceived(chunk => {
            if (streaming && !closed) {
                controller.enqueue(new Uint8Array(chunk));
            }
        });
        if (options.signal?.aborted) {
            abort();
        } else {
            options.signal?.addEventListener('abort', abort, { once: true });
        }
    });
}

export async function request(base, path, token, body, signal, dev = false, stream = false) {
    const url = new URL(base);
    const localPreview = dev && url.protocol === 'http:' && url.hostname === '127.0.0.1';
    if ((!localPreview && url.protocol !== 'https:') || url.username || url.password || url.search || url.hash) {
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
    const address = base.replace(/\/+$/, '') + path;
    const response = stream === 'proxy' && typeof wx !== 'undefined' && typeof wx.request === 'function'
        ? await requestStream(address, options)
        : await fetch(address, options);
    if (!response.ok) {
        const error = new Error('Request failed (HTTP ' + response.status + ').');
        error.status = response.status;
        if (localPreview || response.status === 401) {
            const details = await response.json().catch(() => null);
            if (details?.code === 'pairing_revoked') {
                error.pairingRevoked = true;
            }
            if (localPreview && typeof details?.error === 'string') {
                error.message = details.error;
            }
        }
        throw error;
    }
    return stream ? response : response.json();
}
