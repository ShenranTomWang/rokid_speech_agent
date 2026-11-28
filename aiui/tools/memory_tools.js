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
    description: 'Read a saved tool result file up to 1800 characters. Pass offset "0" first, then use next_offset.',
    fields: ['file', 'offset'],
}, ({ file, offset }, { memory }) => memory.read(file, offset));

register({
    name: 'read_memory',
    description: 'Read durable memory (facts.md). Start with offset "0", then use next_offset if present.',
    fields: ['offset'],
}, ({ offset }, { memory }) => memory.readFacts(offset));

register({
    name: 'edit_memory',
    description: 'Replace one exact passage in facts.md after reading it with read_memory in this turn. '
        + 'Use empty old_text only to initialize empty memory.',
    fields: ['old_text', 'new_text'],
}, ({ old_text, new_text }, { memory }) => memory.editFacts(old_text, new_text));
