export function taskPath(id) {
    if (typeof id !== 'string' || !/^[0-9a-f-]{36}$/i.test(id)) {
        throw new Error('Use a task ID from the task list.');
    }
    return '/tasks/' + id;
}

export function requiredText(value) {
    if (typeof value !== 'string' || !value.trim()) {
        throw new Error('Provide a nonempty instruction.');
    }
    return value.trim();
}

export const codexOptions = {
    model: { type: 'string', description: 'Optional Codex model ID, such as gpt-6.2-sol.' },
    permission: {
        type: 'string',
        enum: ['approve_for_me', 'read_only', 'workspace_write'],
        description: 'Optional Codex permission mode. Approve for me uses automatic review.',
    },
};
