"""What we make of the answers of other services: AI models, weather, the database gateway."""

import asyncio
import json
import math
from types import SimpleNamespace

import httpx
import pytest
from hypothesis import given, strategies as st
from postgrest.exceptions import APIError

from app.agents.item_extraction_agent import _normalize_bounding_box
from app.services.gemini_provider import classify_gemini_error
from app.services.weather_service import WeatherService
from app.utils.db import is_db_connection_error, is_request_not_sent_error
from app.utils.json_utils import safe_extract_json_object
from app.utils.retry import with_retry

THRESHOLDS = (32, 40, 55, 70, 85)


@given(
    fahrenheit=st.floats(-40, 120).filter(lambda t: all(abs(t - limit) > 0.05 for limit in THRESHOLDS)),
    sky=st.sampled_from(["Clear", "Clouds", "Rain", "Snow", "Thunderstorm", "Haze", ""]),
)
def test_the_same_weather_is_dressed_for_the_same_in_both_units(fahrenheit, sky):
    def judged(temp, units):
        answer = {"main": {"temp": temp}, "weather": [{"main": sky}]}
        parsed = WeatherService()._parse_weather_response(answer, units)
        return parsed["temp_category"], parsed["weather_state"]

    celsius = round((fahrenheit - 32) * 5 / 9, 2)
    assert judged(celsius, "metric") == judged(fahrenheit, "imperial")


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=12),
    lambda nested: st.lists(nested, max_size=3) | st.dictionaries(st.text(max_size=6), nested, max_size=3),
    max_leaves=8,
)
prose = st.text("abc .,:!'}]\n", max_size=20)


@given(
    answer=st.dictionaries(st.text(max_size=6), json_values, min_size=1, max_size=4),
    before=st.builds(str.__add__, st.sampled_from(["", "Per {garment} [1st]: "]), prose),
    after=prose | st.text("{[abc", max_size=5),
    fenced=st.booleans(),
)
def test_an_answer_wrapped_in_prose_is_read_whole(answer, before, after, fenced):
    body = json.dumps(answer)
    if fenced and "```" not in body:
        body = f"```json\n{body}\n```"
    assert safe_extract_json_object(f"{before}{body}{after}") == answer


numbers = st.floats(-2000, 2000) | st.sampled_from([math.nan, math.inf, -math.inf]) | st.none() | st.just("wide")
boxes = st.one_of(
    st.lists(numbers, min_size=4, max_size=4),
    *(
        st.fixed_dictionaries({name: numbers for name in names})
        for names in (("x", "y", "width", "height"), ("x1", "y1", "x2", "y2"), ("left", "top", "right", "bottom"))
    ),
)


@given(raw=boxes)
def test_an_accepted_box_lies_inside_the_photo(raw):
    box = _normalize_bounding_box(raw)
    if box is not None:
        assert box["width"] >= 1 and box["height"] >= 1
        assert 0 <= box["x"] and box["x"] + box["width"] <= 100.01
        assert 0 <= box["y"] and box["y"] + box["height"] <= 100.01


@given(
    code=st.sampled_from([400, 401, 403, 404, 408, 409, 413, 422, 429, 500, 502, 503, 504]),
    quota=st.sampled_from(["GenerateRequestsPerDayPerProjectPerModel", "requests_per_day", "RequestsPerMinute", ""]),
    delay=st.none() | st.floats(0, 90).map(lambda seconds: round(seconds, 6)),
)
def test_only_a_failure_that_can_pass_is_retried(code, quota, delay):
    details = {"quotaId": quota} | ({"retryDelay": f"{delay:f}s"} if delay is not None else {})
    retryable, kind, wait = classify_gemini_error(
        SimpleNamespace(code=code, status=None, message="", details=details)
    )
    daily = code == 429 and "day" in quota.lower()
    assert retryable == (code in {408, 429, 500, 502, 503, 504} and not daily)
    assert (kind == "upstream_quota") == (code == 429)
    if code == 429 and not daily and delay is not None:
        assert wait == pytest.approx(delay)


class Failure(Exception):
    def __init__(self, retryable):
        super().__init__("failed")
        self.retryable = retryable


@given(outcomes=st.lists(st.sampled_from(["ok", "again", "never"]), min_size=6, max_size=6), retries=st.integers(0, 4))
def test_a_permanent_failure_is_tried_once_and_attempts_are_bounded(outcomes, retries):
    calls = []

    async def attempt():
        outcome = outcomes[len(calls)]
        calls.append(outcome)
        if outcome != "ok":
            raise Failure(outcome == "again")
        return "done"

    try:
        asyncio.run(
            with_retry(attempt, max_retries=retries, initial_delay=0, jitter=False, should_retry=lambda e: e.retryable)
        )
        assert calls[-1] == "ok"
    except Failure:
        assert calls[-1] == "never" or len(calls) == retries + 1
    assert len(calls) <= retries + 1
    assert all(outcome == "again" for outcome in calls[:-1])


sql_codes = st.sampled_from(["22P02", "23505", "42703", "42501", "PGRST116", "PGRST202", "PGRST301"])
alarming = st.sampled_from(
    ["invalid input syntax for type jsonb", "connection closed", "server disconnected", "pool timeout", "11", ""]
)


@given(code=sql_codes, message=alarming)
def test_an_error_the_database_decided_never_rebuilds_the_connection(code, message):
    error = APIError({"code": code, "message": message, "details": message, "hint": None})
    assert not is_db_connection_error(error)
    assert not is_request_not_sent_error(error)


@given(
    error=st.sampled_from([httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError, httpx.WriteError]),
    message=st.text(max_size=20),
)
def test_a_lost_answer_is_not_mistaken_for_a_request_that_was_never_sent(error, message):
    # The server may have done the work. Only a write that is safe twice may repeat it.
    lost = error(message)
    assert is_db_connection_error(lost)
    assert not is_request_not_sent_error(lost)
