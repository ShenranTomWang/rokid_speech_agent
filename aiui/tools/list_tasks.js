import { register } from './registry.js';

register({
    name: 'list_tasks',
    description: 'Read backend task IDs, statuses, and results.',
    fields: [],
}, function listTasks(_, { send }) {
    return send('/tasks');
});
