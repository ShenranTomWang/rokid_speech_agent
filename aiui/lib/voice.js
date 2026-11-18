export function transcriptOf(results, finalOnly = false) {
    const transcript = [];
    for (let index = 0; index < results.length; index += 1) {
        const result = results[index];
        const text = result?.[0]?.transcript?.trim();
        if (text && (!finalOnly || result.isFinal !== false)) {
            transcript.push(text);
        }
    }
    return transcript.join(' ');
}
