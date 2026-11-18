import './delegate.js';
import './list_tasks.js';
import './steer_task.js';
import './cancel.js';
import './web_search.js';
import { request } from '../lib/http.js';
import { tools } from './registry.js';

export function taskClient(settings, signal) {
    const send = (path, body) => request(settings.taskUrl, path, settings.taskToken, body, signal);
    return {
        list: () => send('/tasks'),
        completions: () => send('/task-completions'),
        acknowledge: ids => send('/task-completions/ack', { ids }),
        definitions: Array.from(tools.values(), tool => ({
            type: 'function',
            function: {
                name: tool.name,
                description: tool.description,
                parameters: {
                    type: 'object',
                    properties: Object.fromEntries(tool.fields.map(field => [field, { type: 'string' }])),
                    required: tool.fields,
                    additionalProperties: false,
                },
            },
        })),
        async execute(name, rawArgs) {
            const tool = tools.get(name);
            if (!tool) {
                throw new Error('Unknown tool.');
            }
            const args = JSON.parse(rawArgs);
            return tool.execute(args, { settings, signal, send });
        },
    };
}
