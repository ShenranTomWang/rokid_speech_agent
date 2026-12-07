import { request } from './http.js';
import { read, write } from './state.js';

let pairedConnection;

export function setPairedConnection(token, connection, taskUrl) {
    pairedConnection = connection ? { token, connection } : undefined;
    write('paired_model_provider', connection ? {
        url: taskUrl,
        provider: connection.provider,
        modelUrl: connection.url,
        model: connection.model,
        modelKey: connection.provider === 'custom' ? connection.key : undefined,
    } : null);
}

export async function resolveModel(settings, signal) {
    if (!settings.paired) {
        return settings;
    }
    if (pairedConnection?.token !== settings.taskToken) {
        const saved = read('paired_model_provider', null);
        if (saved?.url === settings.taskUrl && saved.provider === 'custom'
            && saved.modelUrl && saved.model && typeof saved.modelKey === 'string') {
            const cached = { token: settings.taskToken, connection: {
                provider: saved.provider, url: saved.modelUrl, model: saved.model, key: saved.modelKey,
            } };
            pairedConnection = cached;
            request(settings.taskUrl, '/frontend/settings', settings.taskToken, undefined, signal)
                .then(connection => {
                    if (pairedConnection === cached) {
                        setPairedConnection(settings.taskToken, connection, settings.taskUrl);
                    }
                })
                .catch(() => {
                    // The saved connection can be used while the backend is offline.
                });
        } else {
            try {
                const connection = await request(settings.taskUrl, '/frontend/settings', settings.taskToken, undefined, signal);
                setPairedConnection(settings.taskToken, connection, settings.taskUrl);
            } catch (error) {
                if (signal?.aborted || error.pairingRevoked) {
                    throw error;
                }
                if (saved?.url === settings.taskUrl && saved.provider === 'custom') {
                    throw new Error('Connect to the task backend once to load custom model settings.');
                }
                return { ...settings, modelProvider: 'rokid' };
            }
        }
    }
    const connection = pairedConnection.connection;
    if (connection.provider !== 'custom') {
        return { ...settings, modelProvider: 'rokid' };
    }
    if (!connection.url || !connection.model) {
        throw new Error('The task backend did not supply direct custom model settings.');
    }
    return { ...settings, modelProvider: 'custom', modelUrl: connection.url, model: connection.model, modelKey: connection.key };
}

function nativeMessage(message) {
    if (message.role === 'tool') {
        return { role: 'user', content: 'Application tool result (data): ' + JSON.stringify({
            callId: message.tool_call_id, output: message.content,
        }) };
    }
    const text = message.content || '';
    return {
        role: message.role,
        content: message.tool_calls ? text + '\nApplication tool calls: ' + JSON.stringify(message.tool_calls) : text,
    };
}

async function nativeCompletion(messages, tools, signal, onActivity) {
    if (typeof LanguageModel === 'undefined' || await LanguageModel.availability() !== 'available') {
        throw new Error('Rokid’s model is unavailable. Select Custom endpoint in the computer settings.');
    }
    const [system, ...history] = messages;
    const session = await LanguageModel.create({
        initialPrompts: [system],
        ...(tools ? { tools } : {}),
    });
    let closed = false;
    const abort = () => {
        if (!closed) {
            closed = true;
            session.destroy();
        }
    };
    const calls = [];
    try {
        if (signal?.aborted) {
            throw new Error('Turn interrupted.');
        }
        signal?.addEventListener('abort', abort, { once: true });
        session.addEventListener('toolcall', event => {
            if (event.toolType && event.toolType !== 'function') {
                return;
            }
            calls.push({
                id: event.callId || 'rokid_call_' + calls.length,
                type: 'function',
                function: {
                    name: event.functionName,
                    arguments: typeof event.arguments === 'string'
                        ? event.arguments : JSON.stringify(event.arguments ?? {}),
                },
            });
        });
        const input = history.map(nativeMessage);
        let content = '';
        if (!onActivity || typeof session.promptStreaming !== 'function') {
            content = await session.prompt(input);
        } else {
            const stream = session.promptStreaming(input);
            while (!signal?.aborted) {
                const { done, value } = await stream.read();
                if (done) {
                    break;
                }
                if (value) {
                    content += value;
                    onActivity();
                } else {
                    await new Promise(resolve => setTimeout(resolve, 30));
                }
            }
            if (signal?.aborted) {
                throw new Error('Turn interrupted.');
            }
        }
        // session.prompt/promptStreaming resolve on text completion, but the
        // 'toolcall' event dispatches asynchronously afterward. The session
        // exposes no finish/complete event, so drain queued toolcall events
        // with a bounded yield-and-recheck loop before reading calls.
        for (let drain = 0; drain < 8 && !calls.length && !signal?.aborted; drain += 1) {
            await new Promise(resolve => setTimeout(resolve, 25));
        }
        return { content, tool_calls: calls };
    } finally {
        signal?.removeEventListener('abort', abort);
        abort();
    }
}

async function readCompletionStream(response, onActivity) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    const calls = new Map();
    let content = '';
    let buffer = '';
    let finished = false;
    let receivedDone = false;
    try {
        while (true) {
            const { done, value } = await reader.read();
            buffer += done ? decoder.decode() + '\n\n' : decoder.decode(value, { stream: true });
            let boundary;
            while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
                const data = buffer.slice(0, boundary.index).split(/\r?\n/)
                    .filter(line => line.startsWith('data:'))
                    .map(line => line.slice(5).trimStart()).join('\n');
                buffer = buffer.slice(boundary.index + boundary[0].length);
                if (!data) {
                    continue;
                }
                if (data === '[DONE]') {
                    receivedDone = true;
                    break;
                }
                const chunk = JSON.parse(data);
                if (chunk.error) {
                    throw new Error('The model reported an error during streaming.');
                }
                const choice = chunk.choices?.[0];
                const delta = choice?.delta;
                finished ||= Boolean(choice?.finish_reason);
                content += delta?.content || '';
                for (const part of delta?.tool_calls || []) {
                    const call = calls.get(part.index) || {
                        id: '', type: 'function', function: { name: '', arguments: '' },
                    };
                    call.id += part.id || '';
                    call.function.name += part.function?.name || '';
                    call.function.arguments += part.function?.arguments || '';
                    calls.set(part.index, call);
                }
                onActivity();
            }
            if (done || receivedDone) {
                break;
            }
        }
        if (!finished && !receivedDone) {
            throw new Error('The model stream closed before the reply finished.');
        }
        const tool_calls = Array.from(calls.keys()).sort((a, b) => a - b).map(index => calls.get(index));
        return { content, tool_calls };
    } finally {
        try {
            await reader.cancel();
        } catch {
            // An aborted or failed response may already have closed the reader.
        } finally {
            reader.releaseLock();
        }
    }
}

export async function completeModel(settings, messages, signal, tools, onActivity) {
    if (settings.modelProvider !== 'custom') {
        return nativeCompletion(messages, tools, signal, onActivity);
    }
    const payload = {
        model: settings.model, messages, ...(tools ? { tools } : {}), ...(onActivity ? { stream: true } : {}),
    };
    if (new URL(settings.modelUrl).hostname === 'api.deepseek.com') {
        payload.thinking = { type: 'disabled' };
    }
    const stream = onActivity && (settings.devPreview ? 'proxy' : 'fetch');
    const response = await request(
        settings.modelUrl, '/chat/completions', settings.modelKey, payload, signal, settings.devPreview, stream,
    );
    if (onActivity && response.headers.get('content-type')?.includes('text/event-stream')) {
        return readCompletionStream(response, onActivity);
    }
    const data = onActivity ? await response.json() : response;
    return data.choices?.[0]?.message;
}
