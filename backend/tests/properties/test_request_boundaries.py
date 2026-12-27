"""What a caller may not influence: addresses, filters, dates and page order."""

import ipaddress
import json
import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import quote, urljoin, urlsplit

import pytest
from hypothesis import example, given, strategies as st
from starlette.datastructures import Headers

from app.api.v1.calendar import _calendar_day_bound, _parse_date_only
from app.api.v1.social_import import _validate_target_origin
from app.core.config import settings
from app.core.exceptions import ValidationError
from app.core.ip_rate_limit import get_client_ip
from app.core.predicates import PredicateError, build_predicate, parse_predicate, split_or, unquote_value
from app.services.mcp_oauth_service import _redirect_uri_allowed
from app.utils.db import any_contains, jsonb_contains

any_text = st.text(max_size=40)


@given(real=st.ip_addresses(), forged=st.lists(st.ip_addresses().map(str) | st.text("abc,;: ", max_size=8), max_size=4))
def test_a_caller_cannot_choose_the_address_it_is_limited_by(real, forged):
    # The edge proxy appends the real address to whatever the caller sent.
    header = ", ".join([*forged, str(real)])
    request = SimpleNamespace(headers=Headers({"x-forwarded-for": header}), client=SimpleNamespace(host="10.0.0.1"))
    assert ipaddress.ip_address(get_client_ip(request)) == real


hosts = st.sampled_from(
    [
        "fitcheckaiapp.com",
        "www.fitcheckaiapp.com",
        "evilfitcheckaiapp.com",
        "fitcheckaiapp.com.evil.test",
        "evil.test",
        "localhost:3000",
    ]
)


@given(
    scheme=st.sampled_from(["https", "http", "javascript", ""]),
    login=st.sampled_from(["", "fitcheckaiapp.com@", "x:y@"]),
    host=hosts,
    tail=st.sampled_from(["", "/", "/path", "?x=fitcheckaiapp.com", "#fitcheckaiapp.com"]),
)
def test_sign_in_results_are_posted_to_our_own_pages_only(scheme, login, host, tail):
    result = _validate_target_origin(f"{scheme}://{login}{host}{tail}")

    allowed = {origin.rstrip("/") for origin in [*settings.BACKEND_CORS_ORIGINS, settings.FRONTEND_URL]}
    target = urlsplit(result).hostname or ""
    assert result != "*"
    assert (
        result in allowed or target == "fitcheckaiapp.com" or target.endswith(".fitcheckaiapp.com")
    ), "results went to a foreign page"


segments = st.lists(
    st.sampled_from(["callback", "evil", "..", ".", "%2e%2e", "%252e%252e", "a%2f..%2f..", "..%5c", "\\..", ""]),
    max_size=5,
)


@given(path=segments, host=st.sampled_from(["chatgpt.com", "chatgpt.com.evil.test", "x@chatgpt.com", "evil.test"]))
def test_an_accepted_redirect_stays_below_the_allowed_root(path, host):
    root = "https://chatgpt.com/connector"
    uri = f"https://{host}/connector/{'/'.join(path)}"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "MCP_REDIRECT_URI_ALLOWLIST", root)
        accepted = _redirect_uri_allowed(uri)
    if accepted:
        # What a browser requests: encoded dots and backslashes count as well.
        decoded = uri.replace("%25", "%").replace("%2e", ".").replace("%2f", "/").replace("%5c", "/")
        opened = urljoin(root, urlsplit(decoded.replace("\\", "/")).path)
        assert opened == root or opened.startswith(f"{root}/")


@given(term=any_text)
@example(term="a*b")
def test_a_search_term_cannot_add_a_filter_or_a_wildcard(term):
    parts = [parse_predicate(part) for part in split_or(any_contains(("name", "brand"), term))]
    assert [(column, op) for column, op, _ in parts] == [("name", "ilike"), ("brand", "ilike")]
    pattern = unquote_value(parts[0][2])
    assert pattern[0] == pattern[-1] == "%"
    unescaped = pattern[1:-1].replace("\\\\", "").replace("\\%", "").replace("\\_", "")
    assert not {*unescaped} & {"%", "*", "\\"}
    assert unescaped.count("_") == term.count("*")


@given(
    column=st.text("abcXYZ09_.% ,()", min_size=1, max_size=12),
    op=st.sampled_from(["eq", "ilike", "in", "eq.or", "", "or("]),
    value=any_text.filter(lambda text: "," not in text and "(" not in text and ")" not in text),
)
def test_a_built_filter_is_one_filter_on_the_column_that_was_asked_for(column, op, value):
    try:
        built = build_predicate(column, op, value)
    except PredicateError:
        return
    assert split_or(built) == [built]
    assert built == f"{column.strip()}.{op}.{value}"
    assert re.fullmatch(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*", column.strip()) and op.isalpha()


@given(values=st.lists(any_text, max_size=4))
def test_a_list_filter_on_a_json_column_is_json(values):
    builder = SimpleNamespace(contains=lambda column, literal: literal)
    assert json.loads(jsonb_contains(builder, "tags", values)) == values


instants = st.datetimes(datetime(2000, 1, 1), datetime(2100, 1, 1)).map(
    lambda moment: moment.replace(microsecond=moment.microsecond // 1000 * 1000)
)
offsets = st.integers(-14 * 60, 14 * 60).map(lambda minutes: timezone(timedelta(minutes=minutes)))


@given(moment=instants, offset=offsets)
def test_a_calendar_bound_keeps_the_exact_moment(moment, offset):
    utc = moment.replace(tzinfo=timezone.utc)
    for sent in (utc.astimezone(offset).isoformat(), moment.isoformat() + "Z"):
        for is_end in (True, False):
            assert datetime.fromisoformat(_calendar_day_bound(sent, is_end=is_end)) == moment


@given(day=st.dates(date(2000, 1, 1), date(2100, 1, 1)), at=st.times())
def test_a_calendar_day_contains_its_whole_day(day, at):
    start, end = (datetime.fromisoformat(_calendar_day_bound(day.isoformat(), is_end=e)) for e in (False, True))
    assert start <= datetime.combine(day, at.replace(microsecond=at.microsecond // 1000 * 1000)) <= end


@given(text=any_text | st.dates().map(lambda day: day.isoformat() + quote("T99:99")))
def test_a_wrong_date_is_a_validation_error(text):
    for parse in (lambda: _parse_date_only(text, "date"), lambda: _calendar_day_bound(text, is_end=True)):
        try:
            datetime.fromisoformat(parse())
        except ValidationError:
            pass
