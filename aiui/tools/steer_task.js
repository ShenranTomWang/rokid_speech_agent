import { codexOptions, requiredText, taskPath } from './task_helpers.js';
import { register } from './registry.js';

register({
    name: 'steer_task',
    description: 'Send revised instructions to a running task using its exact ID.',
    optional: codexOptions,
    fields: ['task_id', 'instruction'],
}, function steerTask({ task_id, instruction, model, permission }, { send }) {
    return send(taskPath(task_id) + '/steer', { instruction: requiredText(instruction), model, permission });
});
