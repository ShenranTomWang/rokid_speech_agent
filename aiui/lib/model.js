import { request } from './http.js';
import { read, write } from './state.js';

export async function resolveModel(settings, signal) {
    if (!settings.paired) {
        return settings;
    }
    try {
        const result = await request(settings.taskUrl, '/frontend/settings', settings.taskToken, undefined, signal);
        if (result.provider === 'rokid' || result.provider === 'custom') {
            write('paired_model_provider', { url: settings.taskUrl, provider: result.provider });
            return { ...settings, modelProvider: result.provider };
        }
    } catch (error) {
        if (signal?.aborted || error.pairingRevoked) {
            throw error;
        }
    }
    const saved = read('paired_model_provider', null);
    return { ...settings, modelProvider: saved?.url === settings.taskUrl ? saved.provider : 'rokid' };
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
        if (!onActivity || typeof session.promptStreaming !== 'function') {
            return { content: await session.prompt(input), tool_calls: calls };
        }
        const stream = session.promptStreaming(input);
        let content = '';
        while (!signal?.aborted) {
            const { done, value } = await stream.read();
            if (done) {
                return { content, tool_calls: calls };
            }
            if (value) {
                content += value;
                onActivity();
            } else {
                await new Promise(resolve => setTimeout(resolve, 30));
            }
        }
        throw new Error('Turn interrupted.');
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
    const proxied = settings.paired || settings.devPreview;
    const stream = onActivity && (proxied ? 'proxy' : 'fetch');
    const response = await request(
        settings.modelUrl, '/chat/completions', settings.modelKey, payload, signal, settings.devPreview, stream,
    );
    if (onActivity && response.headers.get('content-type')?.includes('text/event-stream')) {
        return readCompletionStream(response, onActivity);
    }
    const data = onActivity ? await response.json() : response;
    return data.choices?.[0]?.message;
}
