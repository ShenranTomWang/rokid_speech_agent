import './delegate.js';
import './list_active_tasks.js';
import './list_all_tasks.js';
import './reuse_task.js';
import './steer_task.js';
import './cancel.js';
import './web_search.js';
import './memory_tools.js';
import './reply.js';
import { request } from '../lib/http.js';
import { tools } from './registry.js';
import { taskPath } from './task_helpers.js';

export function taskClient(settings, signal, sourceMessage, reply) {
    const send = (path, body) => request(settings.taskUrl, path, settings.taskToken, body, signal, settings.devPreview);
    return {
        listActive: () => send('/tasks?status=active'),
        listAll: () => send('/tasks'),
        completions: () => send('/task-completions'),
        acknowledge: ids => send('/task-completions/ack', { ids }),
        answer: ({ id, revision }, answer) => send(taskPath(id) + '/answer', { revision, answer }),
        followUp: (id, instruction) => send(taskPath(id) + '/follow-up', { instruction }),
        previewInput: () => send('/dev/input', {}),
        definitions: Array.from(tools.values(), tool => ({
            type: 'function',
            function: {
                name: tool.name,
                description: tool.description,
                parameters: {
                    type: 'object',
                    properties: {
                        ...Object.fromEntries(tool.fields.map(field => [field, { type: 'string' }])),
                        ...tool.optional,
                    },
                    required: tool.fields,
                    additionalProperties: false,
                },
            },
        })),
        async execute(name, rawArgs, memory) {
            const tool = tools.get(name);
            if (!tool) {
                throw new Error('Unknown tool.');
            }
            const args = JSON.parse(rawArgs);
            return tool.execute(args, { settings, signal, send, sourceMessage, memory, reply });
        },
    };
}
