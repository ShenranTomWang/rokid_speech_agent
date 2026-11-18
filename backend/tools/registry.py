"""Register model-facing metadata alongside each tool callable."""
TOOLS = {}


def register(name, description, parameters=None):
    if parameters is None:
        parameters = {"type": "object", "properties": {}, "additionalProperties": False}

    def decorate(execute):
        if name in TOOLS:
            raise ValueError(f"Duplicate tool: {name}")
        schema = {"name": name, "description": description, "parameters": parameters}
        TOOLS[name] = (schema, execute)
        return execute

    return decorate
