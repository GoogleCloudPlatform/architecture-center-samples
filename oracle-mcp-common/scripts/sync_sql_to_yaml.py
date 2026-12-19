#!/usr/bin/env python3
"""
sync_sql_to_yaml.py

Detects drift between the standalone SQL files maintained by functional analysts
(mcp-toolbox-ebs/sql/*.sql, mcp-toolbox-peoplesoft/sql/*.sql) and the MCP Toolbox configs (mcp-toolbox-<system>/tools/),
and merges the SQL changes into them: one source.yaml (connection details and authentication, maintained by hand)
plus one <toolset>.yaml per toolset (generated), which the Toolbox merges with --config-folder.

Source of truth:
- mcp-toolbox-<system>/sql/<tool>.sql owns each tool's statement, bind parameters and skill.
- mcp-toolbox-<system>/sql/<tool>.txt (optional) owns the tool's description.
- mcp-toolbox-<system>/tools/source.yaml owns sources, authServices, descriptions of tools without a .txt file, and any extra keys.

Disabled tools: a line starting with "DISABLED:" in <tool>.txt (the rest of the line is the
reason) keeps the .sql and .txt files but leaves the tool out of the config folder and its toolsets,
and removes it if it is already there. The line is not part of the description. Delete the
line to enable the tool again. The SQL file is still parsed, so header errors are reported.

New tools: adding mcp-toolbox-<system>/sql/<tool>.sql adds the tool to the config folder. Its description
comes from <tool>.txt, else from '-- Description:' header lines, else the script prompts
for it (when run in a terminal) and saves the answer to <tool>.txt. Without a terminal
(CI, --no-input) a new tool with no description is an error.

A tool whose header has '-- Requires: wrapper' (execute_sql: its statement is a string expression
over a bind, which the wrapper opens as a dynamic cursor) is only written when the wrapper is on;
without it the tool is left out of the config folder.

SQL file format (the header block ends at the "-- -----" separator line):

    -- Tool: ebs_get_expense_reports
    -- Skill: expense_auditor
    -- Description: Optional; a <tool>.txt file takes precedence. Repeat the
    -- Description: line for multi-line descriptions.
    -- Oracle Bind Variables:
    --   :report_header_id (integer): Expense report header ID.
    -- -----------------------------------------------------------------------------
    WITH params AS (
        SELECT :report_header_id AS report_header_id FROM dual
    )
    SELECT ...;

Every SQL file is validated before anything is written:
- The Tool: name matches the file name.
- Every declared bind is used exactly once (single-bind CTE rule for go-ora).
- Header binds are declared in the order the statement uses them (the Toolbox binds
  parameters by position, not by name).
- No bind is used without being declared in the header.
- Exactly one statement; the trailing ';' is stripped for the config folder.
- The statement doesn't start with a comment (go-ora rejects it with ORA-00900).

Optional PL/SQL security wrapper (--wrap / --no-wrap):
mcp-toolbox-<system>/templates/plsql_wrapper.sql is an anonymous PL/SQL block containing the
placeholder <<SQL_SCRIPT_GOES_HERE>>, e.g. one that sets a security context and returns
the query through DBMS_SQL.RETURN_RESULT. With --wrap, every tool's statement in
mcp-toolbox-<system>/the config folder is rendered into that block and the binds declared in the template's
header are added to each tool's parameters. The .sql files themselves stay plain SQL.
The choice is recorded as a '# PL/SQL wrapper:' line in the the config folder header, so later
runs keep it until --no-wrap is given.

A template bind can be an authenticated parameter, filled by MCP Toolbox from the caller's
verified token instead of by the agent. Declare it in the template header:

    -- Auth: :user_id = google-auth.email

Each wrapped tool then gets 'authRequired: [google-auth]', and the user_id parameter gets
'required: true' and 'authServices: [{name: google-auth, field: email}]'. The auth service
itself ('authServices: google-auth: ...' at the top of the config folder, shipped commented out)
is environment config maintained by hand, like 'sources:'; the sync checks that it exists.

Who verifies the user (--identity {token,agent}, with --wrap):
    token (default)  the Toolbox fills user_id from the caller's verified Google token, as above
                     (authServices + authRequired). Variant name by convention: tools_sec/.
    agent            user_id stays a plain required parameter: no authServices, no authRequired. The
                     calling agent must fill it with an identity it verified itself, so this file must
                     only be deployed behind a PRIVATE service that only that agent can invoke.
                     Variant folder by convention: tools_agent.
The choice is recorded as a '# Identity:' header line, like the wrapper marker. scripts/build_and_validate.py
generates both variants (tools_agent, then tools_sec from it) for you.

Usage:
    python3 scripts/sync_sql_to_yaml.py            # merge SQL changes into the config folder
    python3 scripts/sync_sql_to_yaml.py --check    # report drift, exit 1 if any (CI)
    python3 scripts/sync_sql_to_yaml.py --diff     # also print statement diffs
    python3 scripts/sync_sql_to_yaml.py --prune    # remove tools that have no SQL file
    python3 scripts/sync_sql_to_yaml.py --no-input # never prompt for descriptions
    python3 scripts/sync_sql_to_yaml.py --system peoplesoft --wrap     # enable PL/SQL wrapper
    python3 scripts/sync_sql_to_yaml.py --system peoplesoft --no-wrap  # disable it
    python3 scripts/sync_sql_to_yaml.py --out tools_test1             # write mcp-toolbox-<system>/tools_test1/
    python3 scripts/sync_sql_to_yaml.py --out tools_agent --wrap --identity agent
    python3 scripts/sync_sql_to_yaml.py --out tools_sec --seed-from tools_agent --wrap --identity token

The config folder mcp-toolbox-<system>/tools/ holds source.yaml (the leading comment block with the '# PL/SQL wrapper:'
marker, 'sources:' and 'authServices:') and one <toolset>.yaml per toolset (the tools of that toolset and the
'toolsets:' entry). Start the Toolbox on it with:  toolbox --config-folder mcp-toolbox-<system>/tools
A toolset file is named after the toolset, so a skill called 'source' is refused. Files that carry the
"Generated by" first line are deleted when their toolset disappears; source.yaml never is.
The old single mcp-toolbox-<system>/tools.yaml is read once to create the folder (a migration), and is not written any more.

--out DIRNAME writes the folder mcp-toolbox-<system>/DIRNAME instead of mcp-toolbox-<system>/tools, for testers who want several
variants side by side. The first run seeds it from mcp-toolbox-<system>/tools (sources, authServices, descriptions,
wrapper state); later runs with the same --out update that folder and keep its own settings. mcp-toolbox-<system>/tools
itself is never touched. --seed-from DIRNAME seeds a NEW --out folder from mcp-toolbox-<system>/DIRNAME instead of tools.
A new folder that needs the 'google-auth' service (--wrap with --identity token) gets it defined automatically
as {type: google, clientId: ${GOOGLE_CLIENT_ID}}; mcp-toolbox-<system>/tools/source.yaml itself still must define it by hand.
"""

import argparse
import difflib
import os
import re
import sys

import yaml

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SYSTEMS = ["ebs", "peoplesoft", "jde"]


def system_dir(system):
    """Folder name (relative to the repo root) that holds one system's sql/, tools/, templates/ and install/."""
    return os.path.join(f"oracle-{system}-gemini-enterprise-mcp", "MCPServers", f"mcp-toolbox-{system}")


def existing_systems():
    """Systems whose toolbox folder actually exists in this checkout."""
    return [s for s in SYSTEMS if os.path.isdir(os.path.join(BASE_DIR, system_dir(s), "sql"))]


VALID_TYPES = {"string", "integer", "float", "boolean"}
# Schema prefixes that tools.yaml reads from environment variables, so one set of SQL files serves databases that
# name their schemas differently (a JDE site may have PS920DTA or TESTDTA but no PRODDTA). The .sql files keep the
# literal prefix (they stay runnable in SQLcl); the sync writes ${VAR:default} into the config, which the Toolbox
# expands at start-up, like ${DB_CONNECTION_STRING:...}. A string literal that is exactly a schema name
# ('proddta') is rewritten the same way, for dictionary queries such as ALL_TAB_COLUMNS.OWNER = UPPER('proddta').
SCHEMA_VARS = {"jde": {"proddta": "JDE_DATA_SCHEMA", "prodctl": "JDE_CTL_SCHEMA"}}

SEPARATOR_RE = re.compile(r"^--\s*-{10,}\s*$")
PARAM_RE = re.compile(r"^--\s+:([A-Za-z_]\w*)\s*\((\w+)\)\s*:\s*(.*)$")
BIND_RE = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")

DEFAULT_DIR = "tools"          # mcp-toolbox-<system>/tools/: source.yaml + one <toolset>.yaml per toolset
LEGACY_YAML = "tools.yaml"     # the single-file layout this script used to write (read only, to migrate)
SOURCE_FILE = "source.yaml"    # sources + authServices: environment config maintained by hand
UNGROUPED_FILE = "other_tools.yaml"
GENERATED_MARK = "# Generated by scripts/sync_sql_to_yaml.py"
WRAPPER_REL = os.path.join("templates", "plsql_wrapper.sql")
WRAPPER_PLACEHOLDER = "<<SQL_SCRIPT_GOES_HERE>>"
WRAPPER_MARKER = "# PL/SQL wrapper:"
IDENTITY_MARKER = "# Identity:"
AUTH_RE = re.compile(r"^--\s*Auth:\s*:([A-Za-z_]\w*)\s*=\s*([\w.-]+)\.(\w+)\s*$")


class SqlFileError(Exception):
    pass


def strip_literals_and_comments(sql):
    """Returns (code, comments): SQL with string literals and comments blanked, and the comment text."""
    code, comments = [], []
    i, n = 0, len(sql)
    while i < n:
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end == -1 else end
            comments.append(sql[i:end])
            i = end
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            end = n if end == -1 else end + 2
            comments.append(sql[i:end])
            i = end
        elif sql.startswith("${", i) and sql.find("}", i) != -1:
            code.append("X")  # a Toolbox ${VAR:default} placeholder, not a bind variable
            i = sql.find("}", i) + 1
        elif sql[i] == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'" and j + 1 < n and sql[j + 1] == "'":
                    j += 2
                elif sql[j] == "'":
                    break
                else:
                    j += 1
            code.append("''")
            i = j + 1
        else:
            code.append(sql[i])
            i += 1
    return "".join(code), comments


_LITERAL_OR_COMMENT_RE = re.compile(r"('(?:[^']|'')*'|--[^\n]*|/\*.*?\*/)", re.DOTALL)


def mask_literals_and_comments(sql):
    """Returns a copy of sql of the exact same length with string literal contents and comments replaced by spaces."""
    def _blank(s):
        return re.sub(r"[^\n]", " ", s)

    def _repl(m):
        tok = m.group(0)
        if tok.startswith("'"):
            return "'" + _blank(tok[1:-1]) + "'"
        return _blank(tok)

    return _LITERAL_OR_COMMENT_RE.sub(_repl, sql)


def apply_schema_vars(system, statement):
    """Replaces each configurable schema prefix (for example proddta.) with ${VAR:prefix}. outside literals and comments."""
    mapping = SCHEMA_VARS.get(system)
    if not mapping:
        return statement
    pattern = re.compile(r"\b(" + "|".join(mapping) + r")\.", re.IGNORECASE)
    parts = _LITERAL_OR_COMMENT_RE.split(statement)
    for i in range(0, len(parts), 2):  # even parts are code; odd parts are literals and comments
        parts[i] = pattern.sub(lambda m: "${" + mapping[m.group(1).lower()] + ":" + m.group(1).lower() + "}.", parts[i])
    # a literal that is exactly a schema name ('proddta', for example UPPER('proddta') against ALL_TAB_COLUMNS.OWNER)
    exact = re.compile(r"'(" + "|".join(mapping) + r")'", re.IGNORECASE)
    for i in range(1, len(parts), 2):
        m = exact.fullmatch(parts[i])
        if m:
            parts[i] = "'${" + mapping[m.group(1).lower()] + ":" + m.group(1).lower() + "}'"
    return "".join(parts)


def parse_sql_file(path):
    """Parses a tool SQL file into {name, skill, description, parameters, statement, warnings}."""
    with open(path, encoding="utf-8-sig") as f:
        lines = [line.rstrip() for line in f.read().splitlines()]

    sep = next((i for i, line in enumerate(lines) if SEPARATOR_RE.match(line)), None)
    if sep is None:
        raise SqlFileError("missing '-- -----' header separator line")

    tool = skill = None
    wrapper_required = False
    description, params = [], []
    for line in lines[:sep]:
        m = PARAM_RE.match(line)
        if m:
            pname, ptype, pdesc = m.groups()
            if ptype not in VALID_TYPES:
                raise SqlFileError(f"bind :{pname} has unsupported type '{ptype}' (use one of {sorted(VALID_TYPES)})")
            params.append({"name": pname, "type": ptype, "description": pdesc.strip()})
        elif line.startswith("-- Tool:"):
            tool = line.split(":", 1)[1].strip()
        elif line.startswith("-- Skill:"):
            skill = line.split(":", 1)[1].strip()
        elif line.startswith("-- Requires:"):
            if line.split(":", 1)[1].strip().lower() != "wrapper":
                raise SqlFileError("'-- Requires:' only supports 'wrapper'")
            wrapper_required = True
        elif line.startswith("-- Description:"):
            description.append(line.split(":", 1)[1].strip())

    expected = os.path.splitext(os.path.basename(path))[0]
    if tool != expected:
        raise SqlFileError(f"header '-- Tool: {tool}' does not match file name '{expected}'")
    if not skill:
        raise SqlFileError("missing '-- Skill:' header line")

    body = "\n".join(lines[sep + 1:]).strip()
    code, comments = strip_literals_and_comments(body)
    code = code.rstrip()
    if code.endswith(";"):
        cut = mask_literals_and_comments(body).rfind(";")
        body = (body[:cut] + body[cut + 1:]).rstrip()
        code = code[:-1]
    if not code.strip():
        raise SqlFileError("empty SQL statement")
    if ";" in code:
        raise SqlFileError("more than one statement (found ';' before the end of the file)")
    if body.startswith("--") or body.startswith("/*"):
        raise SqlFileError(
            "statement starts with a comment, which go-ora rejects (ORA-00900); "
            "move the comment above the '-- -----' separator or after the params CTE"
        )

    declared = [p["name"] for p in params]
    if len(set(declared)) != len(declared):
        raise SqlFileError("duplicate bind variables declared in header")
    used = BIND_RE.findall(code)
    for pname in declared:
        count = used.count(pname)
        if count == 0:
            raise SqlFileError(f"declared bind :{pname} is not used in the statement")
        if count > 1:
            raise SqlFileError(
                f"bind :{pname} is used {count} times; bind each parameter once in the "
                f"WITH params AS (SELECT ... FROM dual) CTE and reference p.{pname} elsewhere"
            )
    undeclared = sorted(set(used) - set(declared))
    if undeclared:
        raise SqlFileError(
            "binds used but not declared in the header: " + ", ".join(":" + u for u in undeclared)
            + " (add a '--   :name (type): description' line)"
        )
    if used != declared:
        raise SqlFileError(
            "header declares binds in the order " + ", ".join(":" + d for d in declared)
            + " but the statement uses them in the order " + ", ".join(":" + u for u in used)
            + "; the Toolbox binds parameters by position, so reorder the header lines to match"
        )

    warnings = [
        f"comment contains bind-like text {c.strip()!r}; go-ora may treat it as a bind variable"
        for c in comments if BIND_RE.search(c)
    ]
    return {
        "name": tool,
        "skill": skill,
        "wrapper_required": wrapper_required,
        "description": "\n".join(description),
        "parameters": params,
        "statement": body,
        "warnings": warnings,
    }


def parse_wrapper(path):
    """Parses a PL/SQL wrapper template into {body, before, after} (bind params around the placeholder)."""
    with open(path, encoding="utf-8-sig") as f:
        lines = [line.rstrip() for line in f.read().splitlines()]
    sep = next((i for i, line in enumerate(lines) if SEPARATOR_RE.match(line)), None)
    params, auth = {}, {}
    for line in lines[:sep] if sep is not None else []:
        a = AUTH_RE.match(line)
        if a:
            auth[a.group(1)] = {"name": a.group(2), "field": a.group(3)}
            continue
        if line.startswith("-- Auth:"):
            raise SqlFileError(f"cannot parse {line!r}; expected '-- Auth: :bind = <auth-service>.<token-field>'")
        m = PARAM_RE.match(line)
        if m:
            pname, ptype, pdesc = m.groups()
            if ptype not in VALID_TYPES:
                raise SqlFileError(f"bind :{pname} has unsupported type '{ptype}' (use one of {sorted(VALID_TYPES)})")
            params[pname] = {"name": pname, "type": ptype, "description": pdesc.strip()}

    body = "\n".join(lines[sep + 1 if sep is not None else 0:]).strip()
    code, _ = strip_literals_and_comments(body)
    if code.count(WRAPPER_PLACEHOLDER) != 1:
        raise SqlFileError(f"must contain {WRAPPER_PLACEHOLDER} exactly once, outside comments and strings")
    if not re.match(r"\s*(DECLARE|BEGIN)\b", code, re.IGNORECASE):
        raise SqlFileError("must be an anonymous PL/SQL block starting with DECLARE or BEGIN")
    before_code, after_code = code.split(WRAPPER_PLACEHOLDER)
    before, after = BIND_RE.findall(before_code), BIND_RE.findall(after_code)
    used = before + after
    for pname in params:
        if used.count(pname) != 1:
            raise SqlFileError(f"declared bind :{pname} must be used exactly once (found {used.count(pname)})")
    undeclared = sorted(set(used) - set(params))
    if undeclared:
        raise SqlFileError(
            "binds used but not declared in the header: " + ", ".join(":" + u for u in undeclared)
            + " (add a '--   :name (type): description' line above the '-- -----' separator)"
        )
    for pname, svc in auth.items():
        if pname not in params:
            raise SqlFileError(f"'-- Auth:' line names :{pname}, which is not declared as a bind in the header")
        params[pname]["required"] = True
        params[pname]["authServices"] = [svc]
    return {
        "body": body,
        "before": [params[n] for n in before],
        "after": [params[n] for n in after],
        "auth_services": sorted({svc["name"] for svc in auth.values()}),
    }


def render_wrapper(wrapper, statement):
    """Places the statement at the placeholder, indenting continuation lines to match it."""
    body = wrapper["body"]
    idx = body.index(WRAPPER_PLACEHOLDER)
    lead = body[body.rfind("\n", 0, idx) + 1:idx]
    indent = lead if not lead.strip() else ""
    lines = statement.splitlines()
    inner = lines[0] + "".join("\n" + (indent + line if line.strip() else "") for line in lines[1:])
    return body[:idx] + inner + body[idx + len(WRAPPER_PLACEHOLDER):]


def set_wrapper_marker(header, enabled, rel_template):
    """Adds or removes the '# PL/SQL wrapper:' line at the end of the source.yaml comment header."""
    lines = [line for line in header.splitlines(keepends=True) if not line.startswith(WRAPPER_MARKER)]
    if enabled:
        insert_at = len(lines)
        while insert_at > 0 and not lines[insert_at - 1].strip():
            insert_at -= 1
        short_rel = os.path.basename(os.path.dirname(os.path.dirname(rel_template))) + "/" + WRAPPER_REL
        lines.insert(insert_at, f"{WRAPPER_MARKER} {short_rel} (sync_sql_to_yaml.py --wrap / --no-wrap)\n")
    return "".join(lines)


def set_identity_marker(header, identity):
    """Adds the '# Identity: agent' line (agent-supplied user_id) or removes it (token, the default)."""
    lines = [line for line in header.splitlines(keepends=True) if not line.startswith(IDENTITY_MARKER)]
    if identity == "agent":
        insert_at = len(lines)
        while insert_at > 0 and not lines[insert_at - 1].strip():
            insert_at -= 1
        lines.insert(insert_at, f"{IDENTITY_MARKER} agent (user_id is supplied by the calling agent; "
                                "sync_sql_to_yaml.py --identity agent / token)\n")
    return "".join(lines)


DISABLED_MARKER = "DISABLED:"


def read_description_file(path):
    """Returns (description, disabled_reason); disabled_reason is None unless a DISABLED: line is present."""
    with open(path, encoding="utf-8-sig") as f:
        lines = [line.rstrip() for line in f.read().splitlines()]
    reasons = [line.strip()[len(DISABLED_MARKER):].strip() for line in lines if line.strip().startswith(DISABLED_MARKER)]
    kept = [line for line in lines if not line.strip().startswith(DISABLED_MARKER)]
    return "\n".join(kept).strip(), (reasons[0] or "no reason given") if reasons else None


def prompt_description(system, name, skill, txt_rel):
    """Asks for a new tool's description on the terminal; finishes on an empty line."""
    print(f"\n    New tool '{name}' ({system}, skill: {skill}) has no description ({txt_rel} not found).")
    print("    The description tells the AI agent what the tool returns and when to use it.")
    print("    Type the description; finish with an empty line (empty to skip):")
    lines = []
    while True:
        try:
            line = input("    > ")
        except EOFError:
            break
        if not line.strip():
            break
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


def normalize(stmt):
    return "\n".join(line.rstrip() for line in (stmt or "").strip().splitlines())


def merge_parameters(existing, declared):
    """Header params win for name/type/description; extra keys on existing params are kept."""
    by_name = {p.get("name"): p for p in existing or []}
    merged = []
    for p in declared:
        entry = dict(by_name.get(p["name"], {}))
        if "authServices" not in p:
            entry.pop("authServices", None)
        entry.update(p)
        merged.append(entry)
    return merged


def rebuild_toolsets(existing, tools, skills):
    """Moves tools between toolsets per their SQL skill, keeping existing order where possible."""
    result = {}
    for ts_name, members in (existing or {}).items():
        kept = [t for t in members if t in tools and skills.get(t, ts_name) == ts_name]
        result[ts_name] = kept
    for tool, skill in skills.items():
        if tool not in result.setdefault(skill, []):
            result[skill].append(tool)
    return {k: v for k, v in result.items() if v}


class CustomDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True  # write shared values (e.g. wrapper authServices) out in full, never as &id/*id


def _str_representer(dumper, data):
    if "\n" in data:
        clean = "\n".join(line.rstrip() for line in data.splitlines())
        return dumper.represent_scalar("tag:yaml.org,2002:str", clean, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


CustomDumper.add_representer(str, _str_representer)


def dump_yaml(config, header):
    return header + yaml.dump(config, Dumper=CustomDumper, sort_keys=False)


# ${PS_DB_USER}, ${EBS_GOOGLE_CLIENT_ID}, ... -> ${DB_USER}, ${GOOGLE_CLIENT_ID}: a tools file is already
# per system, so its variables carry no system prefix (the deploy script and the .env.<system>
# files use the plain names). JDE_DATA_SCHEMA / JDE_CTL_SCHEMA are real JDE settings and stay.
_SYSTEM_PREFIXED_VAR = re.compile(r"\$\{(?:PS|EBS|JDE|PEOPLESOFT)_(DB_[A-Z0-9_]+|GOOGLE_CLIENT_ID)((?::[^}]*)?)\}")


def strip_system_prefix(obj):
    """Recursively rewrite system-prefixed ${VAR} placeholders in every string of obj."""
    if isinstance(obj, str):
        return _SYSTEM_PREFIXED_VAR.sub(lambda m: "${" + m.group(1) + m.group(2) + "}", obj)
    if isinstance(obj, list):
        return [strip_system_prefix(v) for v in obj]
    if isinstance(obj, dict):
        return {k: strip_system_prefix(v) for k, v in obj.items()}
    return obj


def _toolset_filename(toolset):
    return f"{toolset}.yaml"


def read_config_dir(path):
    """Reads a config folder: returns (header, config, files).
    header = the leading comment block of source.yaml, config = every file merged into one mapping
    (sources/authServices from source.yaml, tools and toolsets from the rest), files = {name: text}."""
    files = {}
    for name in sorted(os.listdir(path)):
        if name.endswith((".yaml", ".yml")):
            with open(os.path.join(path, name), encoding="utf-8") as f:
                files[name] = f.read()
    header_lines = []
    for line in files.get(SOURCE_FILE, "").splitlines(keepends=True):
        if line.startswith("#") or not line.strip():
            header_lines.append(line)
        else:
            break
    config = {}
    for name, text in files.items():
        part = yaml.safe_load(text) or {}
        for key, value in part.items():
            if key in ("tools", "toolsets"):
                merged = config.setdefault(key, {})
                for k, v in (value or {}).items():
                    if k in merged:
                        raise SqlFileError(f"{os.path.basename(path)}/{name}: {key[:-1]} {k!r} is defined in two files")
                    merged[k] = v
            elif name == SOURCE_FILE:
                config[key] = value
    return "".join(header_lines), config, files


def read_legacy_file(path):
    """Reads the old single tools.yaml: returns (header, config)."""
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    header_lines = []
    for line in raw.splitlines(keepends=True):
        if line.startswith("#") or not line.strip():
            header_lines.append(line)
        else:
            break
    return "".join(header_lines), yaml.safe_load(raw)


def load_config(path):
    """The merged config (sources, authServices, tools, toolsets) of a config folder, or of a single yaml file."""
    if os.path.isdir(path):
        return read_config_dir(path)[1]
    return read_legacy_file(path)[1]


def render_config_dir(config, header):
    """The files of a config folder, as {name: text}: source.yaml (header, sources, authServices, anything else
    that is not a tool) and one <toolset>.yaml per toolset, each with the tools of that toolset."""
    tools = config.get("tools") or {}
    toolsets = config.get("toolsets") or {}
    other = {k: v for k, v in config.items() if k not in ("tools", "toolsets")}
    files = {SOURCE_FILE: dump_yaml(other, header)}
    placed = set()
    note = (f"{GENERATED_MARK} from <system>/sql/*.sql: do not edit by hand.\n"
            f"# Sources and authentication are in {SOURCE_FILE}; the Toolbox merges the files of this folder.\n")
    for ts_name, members in toolsets.items():
        name = _toolset_filename(ts_name)
        if name in files or name == UNGROUPED_FILE:
            raise SqlFileError(f"toolset name {ts_name!r} clashes with the file name {name}")
        files[name] = dump_yaml({"tools": {t: tools[t] for t in members if t in tools},
                                 "toolsets": {ts_name: [t for t in members if t in tools]}}, note + "\n")
        placed.update(members)
    rest = {t: d for t, d in tools.items() if t not in placed}
    if rest:
        files[UNGROUPED_FILE] = dump_yaml({"tools": rest}, note + "\n")
    return files


def write_config_dir(path, files):
    """Writes the files; removes files this script generated earlier that are no longer needed."""
    os.makedirs(path, exist_ok=True)
    for name, text in files.items():
        with open(os.path.join(path, name), "w", encoding="utf-8") as f:
            f.write(text)
    for name in os.listdir(path):
        if name.endswith((".yaml", ".yml")) and name not in files:
            full = os.path.join(path, name)
            with open(full, encoding="utf-8") as f:
                if f.read(len(GENERATED_MARK)) == GENERATED_MARK:
                    os.remove(full)


def sync_system(system, args):
    """Returns (drift_messages, error_messages) for one system; writes mcp-toolbox-<system>/tools/ unless --check."""
    sys_dir = os.path.join(BASE_DIR, system_dir(system))
    out_name = getattr(args, "out", None) or DEFAULT_DIR
    yaml_path = os.path.join(sys_dir, out_name)          # the config folder written
    seed_name = getattr(args, "seed_from", None) or DEFAULT_DIR
    seed_path = yaml_path if os.path.isdir(yaml_path) else os.path.join(sys_dir, seed_name)
    sql_dir = os.path.join(sys_dir, "sql")
    rel_yaml = os.path.relpath(yaml_path, BASE_DIR) + "/"
    legacy = os.path.join(sys_dir, LEGACY_YAML if seed_name == DEFAULT_DIR else seed_name + ".yaml")

    current_files = {}
    if os.path.isdir(seed_path):
        raw_header, raw_config, seed_files = read_config_dir(seed_path)
        if seed_path == yaml_path:
            current_files = seed_files
    elif os.path.isfile(legacy):   # first run after the move from one tools.yaml to a folder: migrate it
        raw_header, raw_config = read_legacy_file(legacy)
        seed_path = legacy
    else:
        return [], [f"{os.path.relpath(seed_path, BASE_DIR)}: not found (the config folder to start from; "
                    f"it needs at least {SOURCE_FILE})"]
    new_file = seed_path != yaml_path
    header = strip_system_prefix(raw_header)
    config = strip_system_prefix(raw_config)
    tools = config.setdefault("tools", {})
    sources = list((config.get("sources") or {}).keys())

    parsed, errors, drift = {}, [], []
    disabled = {}
    for fname in sorted(os.listdir(sql_dir)):
        if not fname.endswith(".sql"):
            continue
        path = os.path.join(sql_dir, fname)
        rel = os.path.relpath(path, BASE_DIR)
        try:
            spec = parse_sql_file(path)
        except SqlFileError as e:
            errors.append(f"{rel}: {e}")
            continue
        for w in spec["warnings"]:
            print(f"    [warn] {rel}: {w}")
        txt_path = os.path.splitext(path)[0] + ".txt"
        if os.path.exists(txt_path):
            spec["description"], reason = read_description_file(txt_path)
            if reason is not None:
                disabled[spec["name"]] = reason
                continue
            if not spec["description"]:
                errors.append(f"{os.path.relpath(txt_path, BASE_DIR)}: description file is empty")
                continue
        spec["statement"] = apply_schema_vars(system, spec["statement"])
        parsed[spec["name"]] = spec

    for fname in sorted(os.listdir(sql_dir)):
        if fname.endswith(".txt") and os.path.splitext(fname)[0] not in parsed and os.path.splitext(fname)[0] not in disabled:
            if not os.path.exists(os.path.join(sql_dir, os.path.splitext(fname)[0] + ".sql")):
                print(f"    [warn] {system_dir(system)}/sql/{fname}: no matching .sql file; ignored")

    for name, reason in sorted(disabled.items()):
        print(f"    [disabled] {system}/{name}: {reason}")

    if errors:
        return drift, errors

    wrapped_before = any(line.startswith(WRAPPER_MARKER) for line in header.splitlines())
    wrap = wrapped_before if args.wrap is None else args.wrap
    identity_before = "agent" if any(line.startswith(IDENTITY_MARKER) and "agent" in line
                                     for line in header.splitlines()) else "token"
    identity = identity_before if getattr(args, "identity", None) is None else args.identity
    wrapper = None
    rel_template = os.path.join(system_dir(system), WRAPPER_REL)
    if not wrap:
        # a tool marked '-- Requires: wrapper' (execute_sql) is never published without the security context
        for name in [n for n, spec in parsed.items() if spec["wrapper_required"]]:
            print(f"    [skip] {system}/{name}: requires the PL/SQL wrapper (sync_sql_to_yaml.py --wrap); left out of {rel_yaml}; it is included in the generated tools_agent/ and tools_sec/ variants")
            del parsed[name]
    if wrap:
        if not os.path.exists(os.path.join(BASE_DIR, rel_template)):
            if args.wrap:
                return drift, [f"{rel_template}: not found; create the template before using --wrap for {system}"]
            return drift, [
                f"{rel_template}: not found, but {rel_yaml} has a '{WRAPPER_MARKER}' line "
                "(restore the template, or run with --no-wrap to stop wrapping)"
            ]
        try:
            wrapper = parse_wrapper(os.path.join(BASE_DIR, rel_template))
        except SqlFileError as e:
            return drift, [f"{rel_template}: {e}"]
        if identity == "agent":
            # user_id is a plain parameter: the agent fills it; no service verifies a token
            for prm in wrapper["before"] + wrapper["after"]:
                prm.pop("authServices", None)
            wrapper["auth_services"] = []
        defined = config.get("authServices") or {}
        if new_file and "google-auth" in wrapper["auth_services"] and "google-auth" not in defined:
            # a generated variant defines the standard service itself; tools/source.yaml's is hand-maintained
            config = {"authServices": {**defined, "google-auth": {"type": "google", "clientId": "${GOOGLE_CLIENT_ID}"}},
                      **{k: v for k, v in config.items() if k != "authServices"}}
            tools = config.setdefault("tools", {})
            defined = config["authServices"]
        missing = [svc for svc in wrapper["auth_services"] if svc not in defined]
        if missing:
            services = ", ".join(missing)
            if new_file:
                how = (f"{rel_yaml} does not exist yet: run once without --wrap to create it, uncomment the "
                       f"'authServices:' block at the top of {rel_yaml}{SOURCE_FILE}, then run again with --wrap (see README §2.6)")
            else:
                how = f"uncomment the 'authServices:' block at the top of {rel_yaml}{SOURCE_FILE} (see README §2.6)"
            return drift, [f"{rel_template} uses auth service(s) {services}, which {rel_yaml} does not define; {how}"]
        wrapper_names = {p["name"] for p in wrapper["before"] + wrapper["after"]}
        for name, spec in parsed.items():
            clash = wrapper_names & {p["name"] for p in spec["parameters"]}
            if clash:
                errors.append(
                    f"{system_dir(system)}/sql/{name}.sql: declares " + ", ".join(":" + c for c in sorted(clash))
                    + f", which {rel_template} already binds"
                )
            spec["statement"] = render_wrapper(wrapper, spec["statement"])
            spec["parameters"] = wrapper["before"] + spec["parameters"] + wrapper["after"]
        if errors:
            return drift, errors
    toggled = wrap != wrapped_before
    if toggled:
        drift.append(f"PL/SQL wrapper {'enabled' if wrap else 'disabled'} ({rel_template})")
        header = set_wrapper_marker(header, wrap, rel_template)
    if wrap and identity != identity_before:
        toggled = True
        drift.append(f"identity {identity_before} -> {identity}")
    if not wrap:
        identity = "token"
    if identity != identity_before or (identity == "agent") != any(l.startswith(IDENTITY_MARKER) for l in header.splitlines()):
        header = set_identity_marker(header, identity)
    # While the wrapper is switched on or off every tool changes; summarise instead of one line per change.
    toggled_tools, toggled_kinds = set(), []

    def note(name, kind, message):
        if toggled:
            toggled_tools.add(name)
            if kind not in toggled_kinds:
                toggled_kinds.append(kind)
        else:
            drift.append(f"{name}: {message}")

    new_tools = {}
    for name, tdef in tools.items():
        if name in disabled:
            drift.append(f"{name}: removed (disabled)")
        elif name in parsed:
            new_tools[name] = tdef
        elif args.prune:
            drift.append(f"{name}: removed (no SQL file)")
        else:
            drift.append(f"{name}: in {rel_yaml} but has no SQL file (use --prune to remove)")
            new_tools[name] = tdef

    for name, spec in parsed.items():
        tdef = new_tools.get(name)
        if tdef is None:
            txt_rel = f"{system_dir(system)}/sql/{name}.txt"
            if not spec["description"] and not args.check and not args.no_input and sys.stdin.isatty():
                spec["description"] = prompt_description(system, name, spec["skill"], txt_rel)
                if spec["description"]:
                    with open(os.path.join(BASE_DIR, txt_rel), "w", encoding="utf-8") as f:
                        f.write(spec["description"] + "\n")
                    print(f"    [+] saved description to {txt_rel}")
            if not spec["description"]:
                errors.append(
                    f"{system_dir(system)}/sql/{name}.sql: new tool has no description; add {txt_rel} "
                    "(or run this script in a terminal to be prompted)"
                )
                continue
            if len(sources) != 1:
                errors.append(f"{rel_yaml}: cannot pick a source for new tool {name} ({len(sources)} sources)")
                continue
            new_tools[name] = {
                "kind": "oracle-sql",
                "source": sources[0],
                "description": spec["description"],
                "parameters": spec["parameters"],
                "statement": spec["statement"],
            }
            if wrapper and wrapper["auth_services"]:
                new_tools[name]["authRequired"] = list(wrapper["auth_services"])
            drift.append(f"{name}: new tool added")
            continue

        if normalize(tdef.get("statement")) != normalize(spec["statement"]):
            note(name, "statement", "statement changed")
            if args.diff:
                for line in difflib.unified_diff(
                    normalize(tdef.get("statement")).splitlines(),
                    normalize(spec["statement"]).splitlines(),
                    fromfile=f"{rel_yaml}:{name}", tofile=f"{system_dir(system)}/sql/{name}.sql", lineterm="",
                ):
                    print(f"      {line}")
            tdef["statement"] = spec["statement"]

        merged = merge_parameters(tdef.get("parameters"), spec["parameters"])
        if merged != tdef.get("parameters"):
            old = [p.get("name") for p in tdef.get("parameters") or []]
            new = [p["name"] for p in merged]
            detail = f" ({old} -> {new})" if old != new else " (type/description)"
            note(name, "parameters", f"parameters changed{detail}")
            tdef["parameters"] = merged

        if spec["description"] and normalize(tdef.get("description")) != normalize(spec["description"]):
            drift.append(f"{name}: description changed")
            tdef["description"] = spec["description"]

        auth_required = list(wrapper["auth_services"]) if wrapper else []
        if (tdef.get("authRequired") or []) != auth_required:
            note(name, "authRequired", f"authRequired changed ({tdef.get('authRequired') or []} -> {auth_required})")
            if auth_required:
                tdef["authRequired"] = auth_required
            else:
                tdef.pop("authRequired", None)

    if errors:
        return drift, errors
    if toggled_tools:
        drift.append(
            f"{len(toggled_tools)} tools {'wrapped' if wrap else 'unwrapped'} "
            f"({', '.join(toggled_kinds)} updated; use --diff to see each statement)"
        )

    skills = {name: spec["skill"] for name, spec in parsed.items()}
    old_toolsets = config.get("toolsets") or {}
    new_toolsets = rebuild_toolsets(old_toolsets, new_tools, skills)
    if new_toolsets != old_toolsets:
        old_skill = {t: ts for ts, members in old_toolsets.items() for t in members}
        for tool, skill in skills.items():
            if old_skill.get(tool) not in (None, skill):
                drift.append(f"{tool}: moved from toolset '{old_skill[tool]}' to '{skill}'")
        if not any("toolset" in d for d in drift):
            drift.append("toolsets reorganised")

    config["tools"] = new_tools
    config["toolsets"] = new_toolsets
    try:
        output = render_config_dir(config, header)
    except SqlFileError as e:
        return drift, [f"{rel_yaml}: {e}"]

    if new_file:
        drift.insert(0, f"new config folder {rel_yaml} (seeded from {os.path.relpath(seed_path, BASE_DIR)})")
    elif output != current_files:
        added = sorted(set(output) - set(current_files))
        removed = sorted(set(current_files) - set(output))
        for name in added:
            drift.append(f"{name}: new file (toolset)")
        for name in removed:
            drift.append(f"{name}: removed (toolset no longer has tools)")
        if not drift:
            drift.append(f"formatting only ({rel_yaml} will be re-serialised)")
    if drift and not args.check:
        write_config_dir(yaml_path, output)
    return drift, errors


def main():
    parser = argparse.ArgumentParser(description="Merge analyst-edited SQL files into the MCP Toolbox config folders (mcp-toolbox-<system>/tools/).")
    parser.add_argument("--check", action="store_true", help="report drift and exit 1 without writing")
    parser.add_argument("--diff", action="store_true", help="print unified diffs of changed statements")
    parser.add_argument("--prune", action="store_true", help="remove tools that have no SQL file from the config folder")
    parser.add_argument("--no-input", action="store_true", help="never prompt for new tool descriptions")
    parser.add_argument("--system", choices=SYSTEMS, action="append", help="limit to one system (repeatable)")
    parser.add_argument("--out", metavar="DIRNAME",
                        help=f"write the config folder mcp-toolbox-<system>/DIRNAME instead of mcp-toolbox-<system>/{DEFAULT_DIR} (seeded from it on first run)")
    parser.add_argument("--identity", choices=("token", "agent"), default=None,
                        help="with --wrap: who supplies user_id. token (default) = Toolbox verifies the Google token "
                             "(authServices); agent = a plain parameter the calling agent fills (remembered in the header)")
    parser.add_argument("--seed-from", metavar="DIRNAME", default=None,
                        help=f"seed a NEW --out folder from mcp-toolbox-<system>/DIRNAME instead of {DEFAULT_DIR}")
    wrap = parser.add_mutually_exclusive_group()
    wrap.add_argument("--wrap", dest="wrap", action="store_const", const=True,
                      help="wrap statements in mcp-toolbox-<system>/templates/plsql_wrapper.sql (remembered in source.yaml)")
    wrap.add_argument("--no-wrap", dest="wrap", action="store_const", const=False,
                      help="stop wrapping statements (remembered in source.yaml)")
    args = parser.parse_args()
    if args.out is not None:
        if os.path.basename(args.out) != args.out or args.out.endswith((".yaml", ".yml")):
            parser.error("--out takes a folder name without a path and without .yaml (for example tools_agent); "
                         "it is created inside each system's folder")

    any_drift = any_error = False
    for system in args.system or existing_systems():
        print(f"[*] {system}: comparing {system_dir(system)}/sql/*.sql with {system_dir(system)}/{args.out or DEFAULT_DIR}/")
        drift, errors = sync_system(system, args)
        for e in errors:
            print(f"    [error] {e}")
        for d in drift:
            print(f"    [drift] {d}")
        if errors:
            any_error = True
            print(f"[!] {system}: SQL validation failed; {args.out or DEFAULT_DIR}/ left unchanged")
        elif drift:
            any_drift = True
            verb = "would update" if args.check else "updated"
            print(f"[+] {system}: {verb} {system_dir(system)}/{args.out or DEFAULT_DIR}/ ({len(drift)} change(s))")
        else:
            print(f"[+] {system}: in sync")

    if any_error:
        sys.exit(2)
    if args.check and any_drift:
        out_flag = f" --out {args.out}" if args.out else ""
        print(f"\n[!] {args.out or DEFAULT_DIR}/ is out of date. Run: python3 scripts/sync_sql_to_yaml.py{out_flag}")
        sys.exit(1)


if __name__ == "__main__":
    main()
