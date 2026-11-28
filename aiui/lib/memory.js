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

function readPage(file, text, offset) {
    const start = Number(offset);
    if (typeof offset !== 'string' || !/^\d+$/.test(offset) || !Number.isSafeInteger(start) || start > text.length) {
        throw new Error('Provide a valid character offset, starting at 0.');
    }
    const content = text.slice(start, start + 1800);
    const end = start + content.length;
    return { file, content, next_offset: end < text.length ? String(end) : null };
}

export function createMemory(older) {
    // Only tool results from this model turn are retained in its context.
    const reads = [];
    const pendingReads = [];

    function exposeReads() {
        for (const entry of pendingReads.splice(0)) {
            reads.push(entry);
        }
    }

    function saveResult(prefix, text) {
        const base = prefix + '_' + Date.now();
        let name = base + '.txt';
        let suffix = 0;
        while (fileContent(name) !== null) {
            suffix += 1;
            name = base + '_' + suffix + '.txt';
        }
        write(key(name), text);
        return name;
    }

    function saveHistory(prefix, messages) {
        const text = format(messages);
        return {
            file: saveResult(prefix, text),
            matches: messages.length,
            preview: text.split('\n').slice(0, 4).join('\n').slice(0, 480),
        };
    }

    return {
        exposeReads,
        saveOverflow(text) {
            return { file: saveResult('tool', text), preview: text.slice(0, 480), truncated: true };
        },
        search(query) {
            const keyword = query.trim().toLowerCase();
            if (!keyword) {
                throw new Error('Provide a keyword or phrase.');
            }
            return saveHistory('search', older.filter(item => item.content.toLowerCase().includes(keyword)));
        },
        peek() {
            return saveHistory('peek', older.slice(-100));
        },
        read(name, offset) {
            if (typeof name !== 'string' || !/^(search|peek|tool)_\d+(_\d+)?\.txt$/.test(name)) {
                throw new Error('Provide a file returned by a tool. Use read_memory for facts.md.');
            }
            const text = fileContent(name);
            if (text === null) {
                throw new Error('File not found: ' + name);
            }
            return readPage(name, text, offset);
        },
        readFacts(offset) {
            const snapshot = fileContent(factsFile) ?? '';
            const page = readPage(factsFile, snapshot, offset);
            pendingReads.push({ snapshot, content: page.content });
            return page;
        },
        editFacts(oldText, newText) {
            const text = fileContent(factsFile) ?? '';
            const matchingRead = reads.some(entry => entry.snapshot === text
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
            write(key(factsFile), text.slice(0, start) + newText + text.slice(start + oldText.length));
            reads.length = 0;
            return { file: factsFile, saved: true };
        },
    };
}
