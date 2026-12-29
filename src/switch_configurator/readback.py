"""Put a freshly read port into what is already known about a switch. No GUI dependencies."""


def block(text, name):
    """The configuration lines of one interface, or an empty list."""
    found = []
    for line in text.splitlines():
        if found and (not line.strip() or not line[0].isspace()): break
        if found or line.rstrip() == "interface " + name: found.append(line.rstrip())
    return found


def with_block(text, name, lines):
    """The configuration with one interface replaced."""
    result, skipping = [], False
    for line in text.splitlines():
        if skipping and line.strip() and line[0].isspace(): continue
        skipping = line.rstrip() == "interface " + name
        result += lines if skipping else [line]
    return "\n".join(result)


def with_row(table, belongs, answer):
    """The table with one line replaced by the matching line of a newer answer, or None if either lacks it."""
    new = next((line for line in answer.splitlines() if belongs(line)), None)
    rows = table.splitlines()
    at = next((i for i, line in enumerate(rows) if belongs(line)), None)
    if new is None or at is None: return None
    rows[at] = new
    return "\n".join(rows)
