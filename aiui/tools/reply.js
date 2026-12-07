import { register } from './registry.js';
import { requiredText } from './task_helpers.js';

register({
    name: 'reply',
    description: 'Post a brief reply to the chat immediately and continue working. '
        + 'Optionally cite a previous message by its message ID. '
        + 'Set send_to_backend only when the user asks you to transmit the text to the targeted Codex message.',
    fields: ['text'],
    optional: {
        message_id: { type: 'string', description: 'Exact message ID shown in chat history, such as msg_12.' },
        send_to_backend: { type: 'boolean', description: 'Send directly to the targeted Codex task.' },
    },
}, ({ text, message_id, send_to_backend }, { reply }) => {
    if (!reply) {
        throw new Error('Chat replies are unavailable.');
    }
    return reply(requiredText(text), message_id, send_to_backend === true);
});
