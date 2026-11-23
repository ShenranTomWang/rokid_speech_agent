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
        if (signal?.aborted) {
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

async function nativeCompletion(messages, tools, signal) {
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
        const content = await session.prompt(history.map(nativeMessage));
        return { content, tool_calls: calls };
    } finally {
        signal?.removeEventListener('abort', abort);
        abort();
    }
}

export async function completeModel(settings, messages, signal, tools) {
    if (settings.modelProvider !== 'custom') {
        return nativeCompletion(messages, tools, signal);
    }
    const response = await request(settings.modelUrl, '/chat/completions', settings.modelKey, {
        model: settings.model, messages, ...(tools ? { tools } : {}),
    }, signal);
    return response.choices?.[0]?.message;
}
