"""Tests for the static migration checker (scripts/check_migrations.py).

``check_migrations.py`` lives at the repo root (``scripts/``, not
``backend/scripts/``), so it is loaded by path the same way the other
script tests resolve their targets. The functions under test are pure: they
neither touch the filesystem nor the network. The ``_roles``
parser is the regression surface for the end-of-statement role-list bug
(a ``CREATE POLICY ... FOR ALL TO public;`` whose TO clause ends the body
must still be detected, not silently skipped).

The real ``check_migrations()`` pass is also exercised end-to-end against
the live migrations directory so a regex change that breaks it fails here
too.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import app

import pytest

REPO_ROOT = Path(app.__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_migrations.py"


@pytest.fixture(scope="module")
def checker():
    """Load check_migrations.py by path and return the module object."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    spec = importlib.util.spec_from_file_location("check_migrations", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _roles(checker, body: str):
    return checker._roles(checker._nest(checker._tokens(body)))


class TestPolicyRoles:
    """The role-list parser must terminate at end-of-body without requiring a
    trailing whitespace + keyword. The body is captured by POLICY_RE which
    strips the closing ``;``, so ``... FOR ALL TO public`` (no trailing gap)
    is a real, common shape."""

    def test_end_of_body_public_role_list(self, checker):
        # The bug case: the TO clause ends the body with no trailing
        # whitespace/USING/WITH/FOR. roles must be ['public'], not None.
        assert _roles(checker, " ON t FOR ALL TO public") == ["public"]

    def test_end_of_body_service_role(self, checker):
        assert _roles(checker, " ON t FOR ALL TO service_role") == ["service_role"]

    def test_to_service_role_using(self, checker):
        assert _roles(checker, " TO service_role USING (TRUE)") == ["service_role"]

    def test_to_public_with_check(self, checker):
        assert _roles(checker, " TO public WITH CHECK (TRUE)") == ["public"]

    def test_to_authenticated_for_select(self, checker):
        assert _roles(checker, " TO authenticated FOR SELECT") == ["authenticated"]

    def test_multi_role_list(self, checker):
        assert _roles(checker, " TO service_role, anon USING (TRUE)"
        ) == ["service_role", "anon"]

    def test_to_role_keyword_prefix(self, checker):
        assert _roles(checker, " TO ROLE service_role USING (TRUE)"
        ) == ["service_role"]

    def test_no_to_clause_returns_none(self, checker):
        assert _roles(checker, " ON t FOR ALL USING (TRUE)") is None


class TestCommentStripping:
    """A trailing ``-- comment`` mentioning a role must not be parsed as a real
    TO grant (the regex runs over the raw body otherwise). Block comments
    (``/* ... */``) must be stripped too, so a role name inside a block comment
    is not misread as a grant."""

    def test_trailing_comment_with_role_word_is_ignored(self, checker):
        body = " FOR ALL USING (TRUE) -- scoped to public"
        stripped = checker._strip_sql_comments(body)
        assert "public" not in stripped
        assert _roles(checker, stripped) is None

    def test_comment_after_real_to_clause_preserves_roles(self, checker):
        body = " TO service_role USING (TRUE) -- note"
        stripped = checker._strip_sql_comments(body)
        assert _roles(checker, stripped) == ["service_role"]

    def test_block_comment_with_role_word_is_ignored(self, checker):
        # A /* ... */ comment inside a policy body must not leak its content
        # into the role-list parse: the parser would otherwise read the
        # ``TO public`` inside the comment as a real grant and falsely flag a
        # safe FOR ALL policy.
        body = " FOR ALL /* TO public */ USING (TRUE)"
        stripped = checker._strip_sql_comments(body)
        assert "public" not in stripped
        assert _roles(checker, stripped) is None

    def test_block_comment_multi_line_is_stripped(self, checker):
        body = " FOR ALL\n  /* scoped\n     TO public */ USING (TRUE)"
        stripped = checker._strip_sql_comments(body)
        assert "public" not in stripped
        assert _roles(checker, stripped) is None

    def test_real_to_clause_survives_block_comment_stripping(self, checker):
        body = " /* preamble */ TO service_role USING (TRUE) /* tail */"
        stripped = checker._strip_sql_comments(body)
        assert _roles(checker, stripped) == ["service_role"]


class TestEndOfBodyPublicIsFlagged:
    """A synthetic policy body that grants FOR ALL TO public at end-of-body
    must be detected as a violation by the full ``check_migrations`` run
    (not silently skipped because roles parsed as None). We synthesize a
    migration file in a tmp dir and point the checker at it."""

    def test_for_all_to_public_at_end_of_body_is_rejected(self, checker, tmp_path, monkeypatch):
        migrations = tmp_path / "migrations"
        migrations.mkdir()
        (migrations / "900_for_all_to_public.sql").write_text(
            'CREATE POLICY "bad" ON public.t FOR ALL TO public;\n',
            encoding="utf-8",
        )
        monkeypatch.setattr(checker, "MIGRATIONS_DIR", migrations)
        rc = checker.check_migrations()
        assert rc == 1, "FOR ALL TO public must be rejected even at end-of-body"

    def test_for_all_to_service_role_at_end_of_body_passes(self, checker, tmp_path, monkeypatch):
        migrations = tmp_path / "migrations"
        migrations.mkdir()
        (migrations / "901_for_all_to_service_role.sql").write_text(
            'CREATE POLICY "Service role manages t" ON public.t FOR ALL TO service_role;\n',
            encoding="utf-8",
        )
        monkeypatch.setattr(checker, "MIGRATIONS_DIR", migrations)
        rc = checker.check_migrations()
        assert rc == 0, "FOR ALL TO service_role at end-of-body must pass"


ROLE_FORMS = [
    "auth.role()",
    "AUTH.ROLE( )",
    "(auth.role())::text",
    "(SELECT auth.role())",
    "( SELECT auth.role() AS role)",
    "((select auth.role() role)::text)",
    "(((auth.role())))",
]
LITERAL_FORMS = ["'service_role'", "'service_role'::varchar(20)", "('service_role')"]
SERVICE_ROLE_GUARDS = [
    guard
    for role in ROLE_FORMS
    for literal in LITERAL_FORMS
    for guard in (f"{role} = {literal}", f"{literal} = {role}")
] + ["auth.role() IN ('service_role')", "(SELECT auth.role()) IN ('service_role'::text)"]


class TestPolicyNames:
    """Policies must be found however their name is written, and only real
    statements count: comments that mention CREATE POLICY are not policies."""

    @pytest.fixture
    def run(self, checker, tmp_path, monkeypatch):
        def _run(sql: str) -> int:
            (tmp_path / "900_case.sql").write_text(sql, encoding="utf-8")
            monkeypatch.setattr(checker, "MIGRATIONS_DIR", tmp_path)
            return checker.check_migrations()

        return _run

    @pytest.mark.parametrize("name", ["open_all", "Open$1", '"open all"', '"it\'s -- open"'])
    @pytest.mark.parametrize("grant", ["TO public USING (true)", "USING (true)", "TO anon"])
    def test_public_for_all_is_rejected(self, run, name, grant):
        assert run(f"CREATE POLICY {name} ON t FOR ALL {grant};") == 1

    def test_only_a_service_role_guard_replaces_the_to_clause(self, run):
        guard = "CREATE POLICY p ON t FOR ALL USING (auth.role() = '{}');"
        assert run(guard.format("service_role")) == 0
        assert run(guard.format("authenticated")) == 1
        assert run(guard.format("anon")) == 1

    def test_every_spelling_of_the_service_role_guard(self, run):
        for guard in SERVICE_ROLE_GUARDS:
            for open_to_all, expression in [
                (0, guard),
                (0, f"({guard})"),
                (0, f"({guard} AND a = 1)"),
                (0, f"a = 1 AND ({guard} OR {guard})"),
                (1, f"{guard} OR true"),
                (1, f"true OR ({guard})"),
                (1, f"({guard} OR a = 1) AND b = 2"),
                (1, f"NOT ({guard})"),
                (1, f"({guard}) = false"),
                (1, f"NOT {guard}"),
                (1, f"({guard}) IS NOT NULL"),
                (1, f"({guard}) = (a = 1)"),
                (1, guard.replace("service_role", "anon")),
                (1, guard.replace("service_role", "authenticated")),
                (1, guard.replace("=", "<>").replace(" IN ", " NOT IN ")),
            ]:
                sql = f"CREATE POLICY p ON t FOR ALL USING ({expression});"
                assert run(sql) == open_to_all, sql
            sql = f'CREATE POLICY "Service role reads" ON t FOR SELECT USING ({guard})'
            assert run(f"{sql};") == 0, sql
            assert run(f"{sql.replace(guard, 'true')};") == 1
            quoted = sql.replace("'", "''")
            assert run(f"DO $$ BEGIN EXECUTE '{quoted}'; END $$;") == 0, quoted
            assert run(f"DO $$ BEGIN EXECUTE '{quoted[:-1]} OR true)'; END $$;") == 1, quoted

    def test_a_wrapper_that_adds_rows_is_not_a_guard(self, run):
        for role in ["auth.role() UNION SELECT 'service_role'", "auth.role() || ''", "role()"]:
            assert run(f"CREATE POLICY p ON t USING ((SELECT {role}) = 'service_role');") == 1

    def test_every_clause_needs_the_service_role_guard(self, run):
        guard = "(auth.role() = 'service_role')"
        policy = "CREATE POLICY p ON t FOR ALL USING {} WITH CHECK {};"
        assert run(policy.format(guard, guard)) == 0
        assert run(policy.format(guard, "(true)")) == 1
        assert run(policy.format("(true)", guard)) == 1
        assert run("CREATE POLICY p ON t FOR ALL;") == 1

    @pytest.mark.parametrize("name", ["%I", "%s", "%1$I"])
    @pytest.mark.parametrize("quote", ["'", "$q$"])
    def test_policy_built_with_format_is_checked(self, run, name, quote):
        def create(clauses: str) -> str:
            sql = f"CREATE POLICY {name} ON %I {clauses}"
            sql = sql.replace("'", "''") if quote == "'" else sql
            return f"DO $$ BEGIN EXECUTE format({quote}{sql}{quote}, a, b); END $$;"

        assert run(create("FOR ALL USING (true)")) == 1
        assert run(create("FOR ALL TO anon USING (true)")) == 1
        assert run(create("FOR ALL TO %I USING (true)")) == 1
        assert run(create("FOR ALL TO service_role USING (true)")) == 0
        assert run(create("FOR ALL USING (auth.role() = 'service_role')")) == 0
        assert run(create("FOR SELECT USING (true)")) == 0
        assert run(create("FOR %s USING (true)")) == 1
        assert run(create("FOR ALL TO service_role")) == 0
        assert run(create("FOR ALL TO service_role, anon")) == 1
        assert run(create("FOR ALL /* TO service_role */ USING (true)")) == 1

    def test_statement_ends_with_the_string_it_is_in(self, run):
        sql = 'CREATE POLICY "Service role manages" ON t FOR ALL TO service_role'
        for quote in ["'", "$$", "$q$"]:
            assert run(f"SELECT run({quote}{sql}{quote}, a);") == 0
            assert run(f"SELECT run({quote}{sql}, anon{quote}, a);") == 1

    def test_last_statement_without_a_semicolon_is_checked(self, run):
        assert run("CREATE POLICY p ON t FOR ALL USING (true)") == 1
        assert run("CREATE POLICY p ON t FOR ALL TO service_role") == 0

    @pytest.mark.parametrize("text", ["to b", "to service_role", "for select", "a; b"])
    def test_words_inside_a_string_are_not_clauses(self, run, text):
        assert run(f"CREATE POLICY p ON t FOR ALL USING (a = '{text}');") == 1
        assert run(f"CREATE POLICY p ON t USING (a = '{text}');") == 1
        assert run(f"CREATE POLICY p ON t TO service_role USING (a = '{text}');") == 0

    @pytest.mark.parametrize("role", ["public", "anon", "service_role, authenticated"])
    def test_alter_policy_to_a_browser_role_is_rejected(self, run, role):
        assert run(f"ALTER POLICY p ON t TO {role};") == 1

    @pytest.mark.parametrize(
        "change",
        [
            "USING (true)",
            "WITH CHECK (true)",
            "USING (auth.role() = 'service_role') WITH CHECK (true)",
            "TO authenticated USING (auth.uid() = user_id)",
            "TO authenticated USING (auth.uid() IN (SELECT id FROM users))",
            "TO authenticated USING (auth.uid() = user_id IS NOT TRUE)",
            "TO authenticated USING (auth.role() = 'service_role')",
            "TO some_role",
        ],
    )
    def test_alter_policy_that_may_open_a_policy_is_rejected(self, run, change):
        assert run(f"ALTER POLICY p ON t {change};") == 1

    @pytest.mark.parametrize(
        "change",
        [
            "TO service_role",
            "TO service_role USING (true)",
            "RENAME TO q",
            "USING (auth.role() = 'service_role')",
        ],
    )
    def test_other_alter_policy_statements_pass(self, run, change):
        assert run(f"ALTER POLICY p ON t {change};") == 0

    @pytest.mark.parametrize(
        "condition",
        [
            "CASE WHEN a = 1 AND {} AND b = 2 THEN true ELSE true END",
            "(SELECT count(*) >= 0 FROM u WHERE a AND {})",
            "EXISTS (SELECT 1 FROM u WHERE {}) OR true",
            "{} AND a = $$x$$ OR true",
        ],
    )
    def test_guard_inside_another_expression_is_not_a_guard(self, run, condition):
        condition = condition.format("auth.role() = 'service_role'")
        assert run(f"CREATE POLICY p ON t FOR ALL USING ({condition});") == 1

    def test_concatenated_policy_is_refused_with_the_reason(self, run, capsys):
        for sql in [
            "'CREATE POLICY p ON ' || tbl || ' FOR ALL TO service_role USING (true)'",
            "'CREATE POLICY ' || name || ' ON t FOR ALL USING (true)'",
            "'/* ' || note || ' */ CREATE POLICY p ON t FOR SELECT USING (true)'",
        ]:
            assert run(f"DO $$ BEGIN EXECUTE {sql}; END $$;") == 1
            assert capsys.readouterr().out.count("cannot check a concatenated policy") == 1
        assert run("COMMENT ON TABLE t IS 'never create policy';") == 0
        assert run("SELECT 'policy ' || 'b'; CREATE POLICY p ON t FOR SELECT USING (true);") == 0

    def test_restrictive_policy_passes(self, run):
        sql = "CREATE POLICY p ON t AS {} FOR ALL TO authenticated USING (a = 1);"
        assert run(sql.format("RESTRICTIVE")) == 0
        assert run(sql.format("PERMISSIVE")) == 1

    def test_policy_without_a_for_clause_is_for_all(self, run):
        assert run("CREATE POLICY p ON t USING (true);") == 1
        assert run("CREATE POLICY p ON t TO service_role USING (true);") == 0

    @pytest.mark.parametrize("name", ["jobs_all", '"jobs all"'])
    def test_service_role_for_all_passes(self, run, name):
        assert run(f"CREATE POLICY {name} ON t FOR ALL TO service_role USING (true);") == 0

    @pytest.mark.parametrize("name", ["service_role_reads", '"Service role reads"'])
    def test_service_role_name_must_be_scoped(self, run, name):
        assert run(f"CREATE POLICY {name} ON t FOR SELECT USING (true);") == 1

    @pytest.mark.parametrize(
        "comment",
        ["-- no CREATE POLICY IF NOT EXISTS here", "/* A CREATE POLICY without TO */"],
    )
    def test_comment_does_not_hide_the_next_policy(self, run, comment):
        assert run(f"{comment}\nCREATE POLICY open_all ON t FOR ALL USING (true);") == 1
        assert run(f"{comment}\nCREATE POLICY own ON t FOR SELECT USING (true);") == 0

    def test_commented_out_policy_is_ignored(self, run):
        assert run('-- CREATE POLICY "old" ON t FOR ALL USING (true);\n') == 0

    def test_comment_marker_inside_a_string_is_text(self, run):
        sql = "INSERT INTO n VALUES ('a -- b'); CREATE POLICY p ON t FOR ALL USING (true);"
        assert run(sql) == 1


class TestRealMigrationsPass:
    """The checker must still pass on the real migrations directory after the
    regex change (no false positives on legitimate policies)."""

    def test_real_migrations_pass(self, checker):
        rc = checker.check_migrations()
        assert rc == 0, "check_migrations must pass on the real migrations dir"

    def test_security_definer_without_browser_revoke_is_rejected(self, checker, tmp_path, monkeypatch):
        migrations = tmp_path / "migrations"
        migrations.mkdir()
        (migrations / "900_security_definer.sql").write_text(
            """
            CREATE FUNCTION public.dangerous(UUID) RETURNS INTEGER AS $$
            BEGIN RETURN 0; END;
            $$ LANGUAGE plpgsql SECURITY DEFINER;
            """,
            encoding="utf-8",
        )
        monkeypatch.setattr(checker, "MIGRATIONS_DIR", migrations)
        rc = checker.check_migrations()
        assert rc == 1
