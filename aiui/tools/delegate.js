import { codexOptions, requiredText } from './task_helpers.js';
import { register } from './registry.js';

register({
    name: 'delegate',
    description: 'Start a backend task for work that requires multiple steps or time. Summarize the requested work in the goal while preserving the details needed to do it.',
    optional: codexOptions,
    fields: ['goal'],
}, function delegate({ goal, model, permission }, { send, sourceMessage }) {
    return send('/tasks', { goal: requiredText(goal), source_message: sourceMessage, model, permission });
});
