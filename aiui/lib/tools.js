import { request } from './http.js';

function taskPath(id) {
    if (typeof id !== 'string' || !/^[0-9a-f-]{36}$/i.test(id)) {
        throw new Error('Use a task ID from the task list.');
    }
    return '/tasks/' + id;
}

function requiredText(value) {
    if (typeof value !== 'string' || !value.trim()) {
        throw new Error('Provide a nonempty instruction.');
    }
    return value.trim();
}

const registry = {
    delegate: {
        description: 'Start a backend task for work that requires multiple steps or time.',
        fields: ['goal'],
        execute: ({ goal }, send) => send('/tasks', { goal: requiredText(goal) }),
    },
    list_tasks: {
        description: 'Read backend task IDs, statuses, and results.',
        fields: [],
        execute: (_, send) => send('/tasks'),
    },
    steer_task: {
        description: 'Send revised instructions to a running task using its exact ID.',
        fields: ['task_id', 'instruction'],
        execute: ({ task_id, instruction }, send) => send(
            taskPath(task_id) + '/steer', { instruction: requiredText(instruction) }
        ),
    },
    cancel: {
        description: 'Cancel a running backend task at the user’s request.',
        fields: ['task_id'],
        execute: ({ task_id }, send) => send(taskPath(task_id) + '/cancel', {}),
    },
};

export function taskClient(settings, signal) {
    const send = (path, body) => request(settings.taskUrl, path, settings.taskToken, body, signal);
    return {
        list: () => send('/tasks'),
        definitions: Object.entries(registry).map(([name, tool]) => ({
            type: 'function',
            function: {
                name,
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
            const tool = Object.prototype.hasOwnProperty.call(registry, name) && registry[name];
            if (!tool) {
                throw new Error('Unknown tool.');
            }
            return tool.execute(JSON.parse(rawArgs), send);
        },
    };
}
