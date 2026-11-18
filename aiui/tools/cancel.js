import { taskPath } from './task_helpers.js';
import { register } from './registry.js';

register({
    name: 'cancel',
    description: 'Cancel a running backend task at the user’s request.',
    fields: ['task_id'],
}, function cancel({ task_id }, { send }) {
    return send(taskPath(task_id) + '/cancel', {});
});
