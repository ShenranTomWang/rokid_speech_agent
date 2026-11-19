import { read, write } from './state.js';

export const factsFile = 'facts.md';

function key(name) {
    if (typeof name !== 'string' || !/^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$/.test(name)) {
        throw new Error('Use a plain file name without a directory.');
    }
    return 'file:' + name;
}

export function fileContent(name) {
    return read(key(name), null);
}

function format(messages) {
    return messages.map(item => item.role + ': ' + item.content).join('\n\n');
}

export function createMemory(older) {
    // Only tool results from this model turn are retained in its context.
    const reads = new Map();
    const pendingReads = [];

    function exposeReads() {
        for (const { name, snapshot, content } of pendingReads.splice(0)) {
            const entries = reads.get(name) || [];
            entries.push({ snapshot, content });
            reads.set(name, entries);
        }
    }

    function saveResult(prefix, messages) {
        const text = format(messages);
        const base = prefix + '_' + Date.now();
        let name = base + '.txt';
        let suffix = 0;
        while (fileContent(name) !== null) {
            suffix += 1;
            name = base + '_' + suffix + '.txt';
        }
        write(key(name), text);
        return {
            file: name,
            matches: messages.length,
            preview: text.split('\n').slice(0, 4).join('\n').slice(0, 480),
        };
    }

    return {
        exposeReads,
        search(query) {
            const keyword = query.trim().toLowerCase();
            if (!keyword) {
                throw new Error('Provide a keyword or phrase.');
            }
            return saveResult('search', older.filter(item => item.content.toLowerCase().includes(keyword)));
        },
        peek() {
            return saveResult('peek', older.slice(-100));
        },
        read(name, offset) {
            const text = fileContent(name);
            if (text === null) {
                throw new Error('File not found: ' + name);
            }
            const start = Number(offset);
            if (!/^\d+$/.test(offset) || !Number.isSafeInteger(start) || start > text.length) {
                throw new Error('Provide a valid character offset, starting at 0.');
            }
            const content = text.slice(start, start + 1800);
            pendingReads.push({ name, snapshot: text, content });
            const end = start + content.length;
            return { file: name, content, next_offset: end < text.length ? String(end) : null };
        },
        write(name, content) {
            if (fileContent(name) !== null) {
                throw new Error('File already exists. Read the file before using edit_file.');
            }
            if (typeof content !== 'string') {
                throw new Error('Provide text content.');
            }
            write(key(name), content);
            return { file: name, saved: true };
        },
        edit(name, oldText, newText) {
            const text = fileContent(name);
            const matchingRead = reads.get(name)?.some(entry => entry.snapshot === text
                && typeof oldText === 'string' && (oldText ? entry.content.includes(oldText) : text === ''));
            if (!matchingRead) {
                throw new Error('Read the current file in this context window, including the text to replace, before editing.');
            }
            if (typeof newText !== 'string') {
                throw new Error('Provide replacement text.');
            }
            const start = text.indexOf(oldText);
            if (start !== text.lastIndexOf(oldText)) {
                throw new Error('The edit text matches more than once. Include more surrounding text.');
            }
            write(key(name), text.slice(0, start) + newText + text.slice(start + oldText.length));
            reads.delete(name);
            return { file: name, saved: true };
        },
    };
}
