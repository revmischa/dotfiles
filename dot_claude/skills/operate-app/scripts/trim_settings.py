#!/usr/bin/env python3
"""Merge a trim file into the settings a scheduled run gets.

Usage: trim_settings.py <approvals.json, or - for none> <trim.json>

Every request of a run carries the definitions of tools, plugins and skills it
never uses. The trim file hides them. It can only take away: anything that could
allow more is refused. Prints the merged JSON.
"""
import json
import sys


# --settings outranks the owner's own settings, so a skill can only be "off":
# "name-only" would bring back one the owner had turned off.
NARROW = {
    "enabledPlugins": lambda v: isinstance(v, dict) and all(x is False for x in v.values()),
    "skillOverrides": lambda v: isinstance(v, dict) and all(x == "off" for x in v.values()),
    "deniedMcpServers": lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v),
}


def merge(base, trim):
    if not isinstance(base, dict) or not isinstance(trim, dict):
        raise ValueError("both files must hold a JSON object")
    out = dict(base)
    for key, value in trim.items():
        if key == "permissions":
            deny = value.get("deny") if isinstance(value, dict) and set(value) == {"deny"} else None
            if not isinstance(deny, list) or not all(isinstance(rule, str) for rule in deny):
                raise ValueError("permissions may only hold a deny list")
            kept = dict(out.get("permissions", {}))
            kept["deny"] = list(dict.fromkeys(kept.get("deny", []) + deny))
            out["permissions"] = kept
        elif key in NARROW and NARROW[key](value):
            if isinstance(value, dict):
                out[key] = {**out.get(key, {}), **value}
            else:
                out[key] = out.get(key, []) + value
        else:
            raise ValueError(f"{key}: not something a trim file may set to that")
    return out


def load(path):
    with open(path) as file:
        return json.load(file)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        print(json.dumps(merge({} if sys.argv[1] == "-" else load(sys.argv[1]), load(sys.argv[2])), indent=2))
    except (OSError, ValueError, TypeError, AttributeError) as error:
        sys.exit(f"trim_settings.py: {sys.argv[2]}: {error}")
