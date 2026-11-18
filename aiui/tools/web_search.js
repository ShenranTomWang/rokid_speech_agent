import { register } from './registry.js';

const endpoint = 'https://api.search.brave.com/res/v1/web/search';

register({
    name: 'web_search',
    description: 'Search the public web for current information and sources during this reply.',
    fields: ['query'],
}, async function webSearch({ query }, { settings, signal }) {
    const key = settings.searchKey;
    if (typeof query !== 'string' || !query.trim()) {
        throw new Error('Enter a search query.');
    }
    const searchTerm = query.trim();
    if (searchTerm.length > 600 || searchTerm.split(/\s+/).length > 75) {
        throw new Error('Search query must be at most 600 characters and 75 words.');
    }
    if (!key) {
        throw new Error('Add a Brave Search API key in Settings to enable web search.');
    }

    const url = endpoint + '?count=5&text_decorations=false&q=' + encodeURIComponent(searchTerm);
    const options = {
        headers: { Accept: 'application/json', 'X-Subscription-Token': key },
        redirect: 'error',
    };
    if (signal) {
        options.signal = signal;
    }

    const response = await fetch(url, options);
    if (!response.ok) {
        throw new Error('Brave Search returned HTTP ' + response.status + '.');
    }
    const data = await response.json();
    const entries = data.web?.results ?? [];
    if (!Array.isArray(entries)) {
        throw new Error('Brave Search returned an invalid result list.');
    }
    const results = entries
        .filter(item => typeof item?.url === 'string' && /^https?:\/\//i.test(item.url))
        .slice(0, 5)
        .map(item => ({
            title: item.title || item.url,
            url: item.url,
            snippet: item.description || '',
        }));
    return { results };
});
