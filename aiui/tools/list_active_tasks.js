import { register } from './registry.js';

register({
    name: 'list_active_tasks',
    description: 'Read the IDs and status of queued and running backend tasks.',
    fields: [],
}, function listActiveTasks(_, { send }) {
    return send('/tasks?status=active');
});
