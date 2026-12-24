#!/usr/bin/env python3
"""Static checks for Supabase migrations.

Catches the RLS policy bug class fixed in migration 043 (and previously 039):
a CREATE POLICY without an explicit TO clause applies to PUBLIC, so a
"Service role can manage ..." FOR ALL policy with USING (TRUE)/WITH CHECK (TRUE)
and no TO clause exposes the table to anon/authenticated PostgREST access.

Rules:
  1. A CREATE POLICY that is FOR ALL (stated or by default) must be ``TO
     service_role``, or have no TO clause and a service-role guard. Browser
     roles get one policy per command. (The intentional PUBLIC read policies in
     007/031 use FOR SELECT, which is allowed without TO.)
  2. A policy whose name starts with "Service role" (or service_role) must be
     ``TO service_role`` or guarded.
  3. ALTER POLICY may only grant ``TO service_role``, and may only set USING or
     WITH CHECK with that clause or a guard.
  4. Migration numeric prefixes must be unique. Documented exception: two
     files intentionally share prefix 002 (docs/references/local-setup.md).

A guard is ``auth.role() = 'service_role'`` as a condition that every USING and
WITH CHECK clause requires: ``guard AND x`` is guarded, ``guard OR x`` is not.
RESTRICTIVE policies only take access away, so rules 1 and 2 skip them. Policies
in string literals (``EXECUTE '...'``, ``format('CREATE POLICY %I ...')``) are
checked, those joined with ``||`` are refused.

Limits: each statement is judged alone, so a policy that a later DROP removes is
still refused. An apostrophe in ``$$...$$`` text or in ``E'\\''`` misleads the
search for string literals. A guard in CASE or in a subquery is not recognized.

Usage (from repo root): python3 scripts/check_migrations.py
"""

import re
import sys
from pathlib import Path
from typing import Iterator, Optional, Union

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "backend" / "db" / "supabase" / "migrations"

# Documented intentional duplicate prefix (002_astrology_profile.sql and
# 002_user_profile_trigger.sql - see docs/references/local-setup.md).
KNOWN_DUPLICATE_PREFIXES = {"002"}

TOKEN_RE = re.compile(r"""'(?:[^']|'')*'|"[^"]*"|\$\w*\$|\w+|::|\|\||\S""")

# A token, or the content of a pair of parentheses.
Node = Union[str, list["Node"]]

SECURITY_DEFINER_FUNCTION_RE = re.compile(
    r"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+(?:public\.)?([a-z0-9_]+)\s*\((?P<args>.*?)\)(?P<header>.*?SECURITY\s+DEFINER)",
    re.DOTALL | re.IGNORECASE,
)
EXECUTE_REVOKE_RE = re.compile(
    r"REVOKE\s+(?:ALL|EXECUTE)\s+ON\s+FUNCTION\s+(?:public\.)?([a-z0-9_]+)\s*\([^;]*?\)\s+FROM\s+([^;]+);",
    re.DOTALL | re.IGNORECASE,
)


def _tokens(sql: str) -> list[str]:
    """Split SQL into tokens, in lower case except for strings and quoted names."""
    return [t if t[0] in "'\"" else t.lower() for t in TOKEN_RE.findall(sql)]


def _policies(tokens: list[str]) -> Iterator[tuple[str, str, list[str]]]:
    """Yield (verb, name, body) of each policy statement, also those in strings.

    The verb is ``||`` for a statement that is put together from strings.
    """
    for i, token in enumerate(tokens):
        if token[0] == "'" and len(token) > 1:
            inner = _tokens(_strip_sql_comments(token[1:-1].replace("''", "'")))
            is_joined = "||" in tokens[max(i - 1, 0) : i + 2]
            if is_joined and re.search(r"\b(create|alter) policy\b", " ".join(inner)):
                yield "||", "", []
            else:
                yield from _policies(inner)
        elif token in ("create", "alter") and tokens[i + 1 : i + 2] == ["policy"]:
            end = tokens.index(";", i) if ";" in tokens[i:] else len(tokens)
            if i + 2 < end:
                yield token, tokens[i + 2].strip('"').strip(), tokens[i + 3 : end]


def _nest(tokens: list[str]) -> list[Node]:
    """Turn each pair of parentheses into a nested list."""
    stack: list[list[Node]] = [[]]
    for token in tokens:
        if token == "(":
            group: list[Node] = []
            stack[-1].append(group)
            stack.append(group)
        elif token != ")":
            stack[-1].append(token)
        elif len(stack) > 1:
            stack.pop()
    return stack[0]


def _split(nodes: list[Node], separator: str) -> list[list[Node]]:
    parts: list[list[Node]] = [[]]
    for node in nodes:
        if node == separator:
            parts.append([])
        else:
            parts[-1].append(node)
    return parts


def _text(nodes: list[Node]) -> str:
    return " ".join(n if isinstance(n, str) else f"( {_text(n)} )" for n in nodes)


def _is_guard(comparison: list[Node]) -> bool:
    """True for ``auth.role() = 'service_role'``, however it is written."""
    text = re.sub(r" :: \w+(?: \( \d+ \))?", "", _text(comparison))
    text = text.replace("auth . role (  )", "ROLE")
    unwrapped = None
    while text != unwrapped:
        unwrapped = text
        text = re.sub(r"\( select ROLE(?: as)?(?: \w+)? \)", "ROLE", text)
        text = re.sub(r"\( (ROLE|'service_role') \)", r"\1", text)
    return text in ("ROLE = 'service_role'", "'service_role' = ROLE", "ROLE in 'service_role'")


def _requires_guard(condition: list[Node]) -> bool:
    """True when the condition can only hold for the service role."""
    if "case" in condition or "select" in condition:
        return False
    alternatives = _split(condition, "or")
    if len(alternatives) > 1:
        return all(map(_requires_guard, alternatives))
    return any(
        _is_guard(part)
        or (len(part) == 1 and isinstance(part[0], list) and _requires_guard(part[0]))
        for part in _split(condition, "and")
    )


def _roles(body: list[Node]) -> Optional[list[str]]:
    """Role names in the ``TO <roles>`` clause; None without one, which means PUBLIC."""
    if "to" not in body:
        return None
    roles: list[str] = []
    for node in body[body.index("to") + 1 :]:
        if node in ("using", "with", "for") or node[:1] == "$":
            break
        if node not in (",", "group", "role"):
            roles.append(str(node).strip('"').lower())
    return roles


def _strip_sql_comments(sql: str) -> str:
    """Remove ``--`` and ``/* ... */`` comments, so that words in them are never
    read as statements or role grants. Comment markers inside string literals
    and quoted names are text and stay.
    """
    return re.sub(
        r"""('(?:[^']|'')*'|"[^"]*")|--[^\n]*|/\*.*?\*/""",
        lambda match: match.group(1) or " ",
        sql,
        flags=re.DOTALL,
    )


def check_migrations() -> int:
    if not MIGRATIONS_DIR.is_dir():
        print(f"error: migrations directory not found: {MIGRATIONS_DIR}")
        return 1

    errors: list[str] = []
    seen_prefixes: dict[str, str] = {}
    security_definer_functions: set[str] = set()
    browser_role_revokes: set[str] = set()

    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        match = re.match(r"^(\d{3})_", path.name)
        if match:
            prefix = match.group(1)
            if prefix in seen_prefixes and prefix not in KNOWN_DUPLICATE_PREFIXES:
                errors.append(
                    f"{path.name}: duplicate migration prefix {prefix} "
                    f"(also used by {seen_prefixes[prefix]})"
                )
            seen_prefixes[prefix] = path.name

        text = _strip_sql_comments(path.read_text(encoding="utf-8"))
        function_blocks = re.split(
            r"(?=CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\b)",
            text,
            flags=re.IGNORECASE,
        )
        for block in function_blocks:
            function = SECURITY_DEFINER_FUNCTION_RE.search(block)
            if function is None:
                continue
            if re.search(r"\bRETURNS\s+TRIGGER\b", function.group("header"), re.IGNORECASE):
                continue
            security_definer_functions.add(function.group(1).lower())
        for revoke in EXECUTE_REVOKE_RE.finditer(text):
            roles = {role.strip().strip('"').lower() for role in revoke.group(2).split(",")}
            if {"public", "anon", "authenticated"}.issubset(roles):
                browser_role_revokes.add(revoke.group(1).lower())
        for verb, name, tokens in _policies(_tokens(text)):
            if verb == "||":
                errors.append(
                    f"{path.name}: cannot check a concatenated policy - use format() instead"
                )
                continue
            body = _nest(tokens)
            roles = _roles(body)
            conditions = [
                node
                for before, node in zip(body, body[1:])
                if before in ("using", "check") and isinstance(node, list)
            ]
            is_guarded = bool(conditions) and all(map(_requires_guard, conditions))
            to_service_role = roles == ["service_role"]
            if "restrictive" in body or "rename" in body:
                continue
            if verb == "alter":
                if not to_service_role and (roles or not is_guarded):
                    errors.append(
                        f"{path.name}: ALTER POLICY \"{name}\" opens a policy to other roles "
                        f"than service_role - create a policy per command instead"
                    )
                continue
            # Without a FOR clause a policy covers ALL commands.
            command = body[body.index("for") + 1 :][:1] if "for" in body else []
            has_for_all = command not in (["select"], ["insert"], ["update"], ["delete"])
            if has_for_all and roles is None and not is_guarded:
                errors.append(
                    f"{path.name}: policy \"{name}\" is FOR ALL without an explicit "
                    f"TO clause or auth.role() guard - it applies to PUBLIC"
                )
            elif has_for_all and roles is not None and not to_service_role:
                errors.append(
                    f"{path.name}: policy \"{name}\" is FOR ALL to {', '.join(roles)} - "
                    f"FOR ALL is only for service_role, write one policy per command"
                )
            named_service_role = name.lower().replace("_", " ").startswith("service role")
            if named_service_role and not to_service_role and not is_guarded:
                errors.append(
                    f"{path.name}: policy \"{name}\" claims service-role-only access but "
                    f"is neither TO service_role nor guarded by auth.role()"
                )

    for function_name in sorted(security_definer_functions - browser_role_revokes):
        errors.append(
            f"security definer function {function_name} lacks an explicit "
            "REVOKE EXECUTE from PUBLIC, anon, and authenticated"
        )

    if errors:
        print("Migration checks FAILED:")
        for error in errors:
            print(f"  - {error}")
        return 1

    print(
        f"Migration checks OK ({len(list(MIGRATIONS_DIR.glob('*.sql')))} files, "
        f"no unscoped FOR ALL policies, no duplicate prefixes)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(check_migrations())
