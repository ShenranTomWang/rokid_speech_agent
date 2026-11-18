export const tools = new Map();

export function register({ name, description, fields }, execute) {
    if (tools.has(name)) {
        throw new Error('Duplicate tool: ' + name);
    }
    tools.set(name, { name, description, fields, execute });
}
