import { register } from './registry.js';

register({
    name: 'search_history',
    description: 'Search compacted chat messages by keyword or exact phrase. Saves full results to a file.',
    fields: ['query'],
}, ({ query }, { memory }) => memory.search(query));

register({
    name: 'peek_history',
    description: 'Save up to 100 messages immediately before the visible recent context to a file.',
    fields: [],
}, (_, { memory }) => memory.peek());

register({
    name: 'read_file',
    description: 'Read a local file up to 1800 characters. Pass offset "0" first, then use next_offset.',
    fields: ['file', 'offset'],
}, ({ file, offset }, { memory }) => memory.read(file, offset));

register({
    name: 'write_file',
    description: 'Create a local text or Markdown file. Use facts.md for important durable facts.',
    fields: ['file', 'content'],
}, ({ file, content }, { memory }) => memory.write(file, content));

register({
    name: 'edit_file',
    description: 'Replace one exact passage in a file. First read that passage in the current model context.',
    fields: ['file', 'old_text', 'new_text'],
}, ({ file, old_text, new_text }, { memory }) => memory.edit(file, old_text, new_text));
