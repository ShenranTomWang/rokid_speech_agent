import { register } from './registry.js';

register({
    name: 'list_all_tasks',
    description: 'Read all backend tasks, including completed results and IDs for reuse.',
    fields: [],
}, function listAllTasks(_, { send }) {
    return send('/tasks');
});
