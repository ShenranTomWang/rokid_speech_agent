import { requiredText } from './task_helpers.js';
import { register } from './registry.js';

register({
    name: 'delegate',
    description: 'Start a backend task for work that requires multiple steps or time.',
    fields: ['goal'],
}, function delegate({ goal }, { send, sourceMessage }) {
    return send('/tasks', { goal: requiredText(goal), source_message: sourceMessage });
});
