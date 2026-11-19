import { codexOptions, requiredText, taskPath } from './task_helpers.js';
import { register } from './registry.js';

register({
    name: 'reuse_task',
    description: 'Start a follow-up using a completed task’s goal, guidance, and final reply. Use its exact ID.',
    optional: codexOptions,
    fields: ['task_id', 'instruction'],
}, function reuseTask({ task_id, instruction, model, permission }, { send, sourceMessage }) {
    return send(taskPath(task_id) + '/reuse', {
        instruction: requiredText(instruction), source_message: sourceMessage, model, permission,
    });
});
