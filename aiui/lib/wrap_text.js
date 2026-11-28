export function wrapText(text, width, measure) {
    return text.split(/\r\n|\r|\n/).map(paragraph => {
        const lines = [];
        let line = '';
        for (const word of paragraph.match(/\S+/g) || []) {
            const candidate = line ? line + ' ' + word : word;
            if (line && measure(candidate) > width) {
                lines.push(line);
                line = word;
            } else {
                line = candidate;
            }
        }
        lines.push(line);
        return lines.join('\n');
    }).join('\n');
}
