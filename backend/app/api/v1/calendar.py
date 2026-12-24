"""
Calendar API routes.

Implements the endpoints described in docs/references/api-spec.md:
- POST /api/v1/calendar/connect
- GET /api/v1/calendar/events
- POST /api/v1/calendar/events/{id}/outfit

For MVP, external provider sync is not implemented. We store the connection and
events in Supabase tables so the user can plan outfits against events.
"""

import uuid
from datetime import timezone
from app.utils.datetime_util import parse_utc_datetime, utcnow_iso
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from supabase import Client

from app.core.concurrency import PER_USER_LOCK
from app.core.exceptions import (
    CalendarEventNotFoundError,
    DatabaseError,
    NotFoundError,
    OutfitNotFoundError,
    ValidationError,
)
from app.core.logging_config import get_context_logger
from app.core.security import get_current_user_email
from app.api.v1.deps import get_active_user_id
from app.db.connection import get_db
from app.models.common import sent_fields
from app.services import calendar_service

logger = get_context_logger(__name__)

router = APIRouter()


# ============================================================================
# MODELS
# ============================================================================


class CalendarConnectRequest(BaseModel):
    provider: str = Field(..., description="google|apple|outlook|local")
    auth_code: Optional[str] = Field(None, description="OAuth auth code (if applicable)")


class CalendarConnectionData(BaseModel):
    id: str
    provider: str
    email: Optional[str] = None
    connected_at: str
    # Soft-disable state (calendar_connections.is_active, migration 001).
    # The Flutter client reads 'is_active' and defaults to connected=True
    # when absent, so omitting it made a disconnected provider still report
    # hasConnectedCalendar=true and hid the connect affordance. Defaults to
    # True for legacy rows predating the column. The table has no
    # is_connected column — is_active is the only source of truth.
    is_active: bool = True


class CalendarEventData(BaseModel):
    id: str
    calendar_id: Optional[str] = None
    title: str
    description: Optional[str] = None
    start_time: str
    end_time: str
    location: Optional[str] = None
    is_all_day: bool = False
    outfit_id: Optional[str] = None
    event_type: str = Field("other", max_length=30)


class AssignOutfitRequest(BaseModel):
    outfit_id: str


class CreateEventRequest(BaseModel):
    title: str = Field(..., max_length=500)
    description: Optional[str] = None
    start_time: str
    end_time: str
    location: Optional[str] = Field(None, max_length=500)
    calendar_id: Optional[str] = None
    is_all_day: bool = False
    outfit_id: Optional[str] = None
    event_type: str = Field("other", max_length=30)


class UpdateEventRequest(BaseModel):
    title: Optional[str] = Field(None, max_length=500)
    description: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    location: Optional[str] = Field(None, max_length=500)
    is_all_day: Optional[bool] = None
    outfit_id: Optional[str] = None
    event_type: Optional[str] = Field(None, max_length=30)


# ============================================================================
# ENDPOINTS
# ============================================================================


@router.get("", response_model=Dict[str, Any])
async def calendar_root():
    """Root handler for the calendar router.

    Some clients (and probes) GET the bare ``/api/v1/calendar`` path; without a
    root handler it 404s and adds log noise. The real functionality lives under
    ``/connect``, ``/connections`` and ``/events``. (RCA 2026-08-05: 404 noise.)
    """
    return {
        "service": "calendar",
        "endpoints": ["/connect", "/connections", "/events"],
    }


@router.post("/connect", response_model=Dict[str, Any])
async def connect_calendar(
    request: CalendarConnectRequest,
    user_id: str = Depends(get_active_user_id),
    user_email: Optional[str] = Depends(get_current_user_email),
    db: Client = Depends(get_db),
):
    """Connect a calendar provider.

    For MVP, we record the connection and return it.
    """
    provider = request.provider.lower().strip()
    if provider not in {"google", "apple", "outlook", "local"}:
        raise ValidationError(
            message="Invalid calendar provider",
            details={"provider": provider, "allowed": ["google", "apple", "outlook", "local"]}
        )

    try:
        # One connection per provider per user. No unique constraint enforces
        # that, so the lock keeps two quick connects from both inserting.
        async with PER_USER_LOCK(user_id):
            existing = await calendar_service.fetch_connection_by_provider(db, user_id, provider)

            now = utcnow_iso()
            existing_row = existing.data if existing is not None else None
            if existing_row:
                update = {
                    "email": user_email,
                    "auth_code": request.auth_code,
                    "connected_at": now,
                    "updated_at": now,
                    "is_active": True,
                }
                result = await calendar_service.update_connection_row(db, existing_row, update)
                row = (result.data or [None])[0]
                logger.info(
                    "Calendar connection updated",
                    user_id=user_id,
                    provider=provider,
                    connection_id=existing_row["id"]
                )
            else:
                connection_id = str(uuid.uuid4())
                insert = {
                    "id": connection_id,
                    "user_id": user_id,
                    "provider": provider,
                    "email": user_email,
                    "auth_code": request.auth_code,
                    "connected_at": now,
                    "created_at": now,
                    "updated_at": now,
                    "is_active": True,
                }
                result = await calendar_service.insert_connection(db, insert)
                row = (result.data or [None])[0]
                logger.info(
                    "Calendar connection created",
                    user_id=user_id,
                    provider=provider,
                    connection_id=connection_id
                )

        if not row:
            raise DatabaseError(
                message="Failed to connect calendar",
                operation="calendar_connection_upsert"
            )

        data = CalendarConnectionData(
            id=row["id"],
            provider=row["provider"],
            email=row.get("email"),
            connected_at=row.get("connected_at") or now,
            is_active=(row.get("is_active", True) is not False),
        )
        return {"data": data.model_dump(), "message": "Connected"}

    except (ValidationError, DatabaseError):
        raise
    except Exception as e:
        logger.error(
            "Calendar connect error",
            user_id=user_id,
            provider=provider,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to connect calendar",
            operation="calendar_connection"
        )


@router.get("/connections", response_model=Dict[str, Any])
async def list_calendar_connections(
    user_id: str = Depends(get_active_user_id),
    db: Client = Depends(get_db),
):
    """List connected calendar providers for the user."""
    try:
        res = await calendar_service.fetch_connections(db, user_id)
        connections: List[CalendarConnectionData] = []
        for row in res.data or []:
            connections.append(
                CalendarConnectionData(
                    id=row["id"],
                    provider=row.get("provider") or "",
                    email=row.get("email"),
                    connected_at=row.get("connected_at") or row.get("created_at") or utcnow_iso(),
                    is_active=(row.get("is_active", True) is not False),
                )
            )
        logger.debug(
            "Calendar connections retrieved",
            user_id=user_id,
            count=len(connections)
        )
        return {"data": {"connections": [c.model_dump() for c in connections]}, "message": "OK"}
    except Exception as e:
        logger.error(
            "Calendar connections error",
            user_id=user_id,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to fetch calendar connections",
            operation="list_calendar_connections"
        )


@router.delete("/connections/{connection_id}", response_model=Dict[str, Any])
async def disconnect_calendar(
    connection_id: str,
    user_id: str = Depends(get_active_user_id),
    db: Client = Depends(get_db),
):
    """Disconnect a calendar provider (soft disable)."""
    try:
        await _require_owned_connection(db, connection_id, user_id)

        now = utcnow_iso()
        await calendar_service.deactivate_connection(db, connection_id, now)
        logger.info(
            "Calendar connection disconnected",
            user_id=user_id,
            connection_id=connection_id
        )
        return {"data": {"id": connection_id, "is_active": False, "updated_at": now}, "message": "OK"}
    except NotFoundError:
        raise
    except Exception as e:
        logger.error(
            "Disconnect calendar error",
            user_id=user_id,
            connection_id=connection_id,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to disconnect calendar",
            operation="disconnect_calendar"
        )


def _parse_date_only(value: str, field_name: str) -> str:
    """Normalize a client-supplied date/datetime string to YYYY-MM-DD.

    Accepts both a bare date (web frontend) and a full ISO datetime with
    milliseconds (Flutter's DateTime.toIso8601String()) - either way we only
    need the date component for the day-boundary filters below.
    """
    parsed = parse_utc_datetime(value)
    if parsed is None:
        raise ValidationError(f"Invalid {field_name}: {value}")
    return parsed.date().isoformat()


def _calendar_day_bound(value: str, *, is_end: bool) -> str:
    """Turn a date-range filter value into a naive-UTC TIMESTAMP literal.

    Date-only values (``YYYY-MM-DD``, the web client) mean UTC-midnight
    boundaries. Full ISO instants (Flutter converts its local month-midnight
    to UTC before sending, e.g. ``2026-08-01T18:30:00.000Z``) keep their
    exact time — A4-02: truncating them to the UTC date shifted the window
    by the device's UTC offset, so events near local midnight were grouped
    on the wrong day in month views and dropped from week-range fetches.

    Returns a timezone-free string because the column is
    ``TIMESTAMP WITHOUT TIME ZONE`` holding UTC instants.
    """
    if "T" in value:
        parsed = parse_utc_datetime(value)
        if parsed is None:
            raise ValidationError(f"Invalid date range bound: {value}")
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
    day = _parse_date_only(value, "date")
    return f"{day}T23:59:59.999" if is_end else f"{day}T00:00:00"


def _validate_event_time_window(
    start_time: str,
    end_time: str,
    is_all_day: bool,
) -> None:
    """Validate an event's time window before it reaches the TIMESTAMP columns.

    Raises ValidationError (422) when:
    - either time does not parse as ISO-8601 ('Z' suffix normalized) — bare
      strings used to 500 at the DB with 22007;
    - a timed event ends before it starts;
    - an all-day event's end date precedes its start date. All-day events
      compare dates only: clients send date-only or picker-derived times
      (e.g. 9:00-10:00) for those, so a same-day all-day event must not be
      rejected on time-of-day alone.
    """
    start_dt = parse_utc_datetime(start_time)
    if start_dt is None:
        raise ValidationError(f"Invalid start_time: {start_time}")
    end_dt = parse_utc_datetime(end_time)
    if end_dt is None:
        raise ValidationError(f"Invalid end_time: {end_time}")
    if is_all_day:
        if end_dt.date() < start_dt.date():
            raise ValidationError(
                "end_time must be on or after start_time for all-day events"
            )
    elif end_dt < start_dt:
        raise ValidationError("end_time must be on or after start_time")


@router.get("/events", response_model=Dict[str, Any])
async def get_calendar_events(
    start_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    limit: int = Query(500, ge=1, le=1000, description="Max events to return"),
    offset: int = Query(0, ge=0),
    user_id: str = Depends(get_active_user_id),
    db: Client = Depends(get_db),
):
    """Get calendar events in a date range.

    Both dates are optional, so without a bound this returned the user's
    entire event history in one response. Default limit is deliberately
    generous (500): existing clients send neither limit nor offset and expect
    a whole month/year of events back.
    """
    try:
        start_bound = _calendar_day_bound(start_date, is_end=False) if start_date else None
        end_bound = _calendar_day_bound(end_date, is_end=True) if end_date else None

        # Fetch one past the limit so has_more is known without a second
        # count query (items.py pays for count="exact" because it renders
        # page numbers; the calendar only needs "is there more").
        result = await calendar_service.fetch_events_page(db, user_id, start_bound, end_bound, offset, limit)
        rows = list(result.data or [])
        has_more = len(rows) > limit
        events: List[CalendarEventData] = []
        for row in rows[:limit]:
            events.append(
                CalendarEventData(
                    id=row["id"],
                    calendar_id=row.get("calendar_id"),
                    title=row.get("title") or "",
                    description=row.get("description"),
                    start_time=row.get("start_time"),
                    end_time=row.get("end_time"),
                    location=row.get("location"),
                    is_all_day=bool(row.get("is_all_day", False)),
                    outfit_id=row.get("outfit_id"),
                    event_type=row.get("event_type") or "other",
                )
            )

        logger.debug(
            "Calendar events retrieved",
            user_id=user_id,
            start_date=start_date,
            end_date=end_date,
            count=len(events)
        )
        return {
            "data": {
                "events": [e.model_dump() for e in events],
                "limit": limit,
                "offset": offset,
                "has_more": has_more,
            },
            "message": "OK",
        }

    except ValidationError:
        raise
    except Exception as e:
        logger.error(
            "Calendar events error",
            user_id=user_id,
            start_date=start_date,
            end_date=end_date,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to fetch calendar events",
            operation="get_calendar_events"
        )


async def _require_owned_connection(db: Client, connection_id: str, user_id: str) -> None:
    """404 for an unknown or foreign calendar connection."""
    connection = await calendar_service.fetch_owned_connection(db, connection_id, user_id)
    if not connection or not connection.data:
        raise NotFoundError(
            message="Calendar connection not found",
            resource_type="calendar_connection",
            resource_id=connection_id,
        )


async def _require_owned_outfit(db: Client, outfit_id: str, user_id: str) -> None:
    """A4-05: 404 for an unknown or foreign outfit, before the FK write."""
    outfit = await calendar_service.fetch_owned_outfit(db, outfit_id, user_id)
    if not outfit or not outfit.data:
        raise OutfitNotFoundError(outfit_id=outfit_id)


@router.post("/events", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
async def create_calendar_event(
    request: CreateEventRequest,
    user_id: str = Depends(get_active_user_id),
    db: Client = Depends(get_db),
):
    """Create an in-app calendar event (local planning)."""
    try:
        _validate_event_time_window(request.start_time, request.end_time, request.is_all_day)
        if request.calendar_id is not None:
            await _require_owned_connection(db, request.calendar_id, user_id)
        if request.outfit_id is not None:
            await _require_owned_outfit(db, request.outfit_id, user_id)
        event_id = str(uuid.uuid4())
        now = utcnow_iso()
        insert = {
            "id": event_id,
            "user_id": user_id,
            "calendar_id": request.calendar_id,
            "title": request.title,
            "description": request.description,
            "start_time": request.start_time,
            "end_time": request.end_time,
            "location": request.location,
            "is_all_day": request.is_all_day,
            "outfit_id": request.outfit_id,
            "event_type": request.event_type,
            "created_at": now,
            "updated_at": now,
        }
        result = await calendar_service.insert_event(db, insert)
        row = (result.data or [None])[0]
        if not row:
            raise DatabaseError(
                message="Failed to create calendar event",
                operation="create_calendar_event"
            )
        logger.info(
            "Calendar event created",
            user_id=user_id,
            event_id=event_id,
            title=request.title
        )
        return {"data": row, "message": "Created"}
    except (DatabaseError, NotFoundError, ValidationError):
        raise
    except Exception as e:
        logger.error(
            "Create calendar event error",
            user_id=user_id,
            title=request.title,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to create event",
            operation="create_calendar_event"
        )


@router.put("/events/{event_id}", response_model=Dict[str, Any])
async def update_calendar_event(
    event_id: str,
    request: UpdateEventRequest,
    user_id: str = Depends(get_active_user_id),
    db: Client = Depends(get_db),
):
    """Update a calendar event."""
    try:
        # Verify event exists and belongs to user. The existing time/all-day
        # fields are loaded too so the window validation below can use them:
        # selecting only `id` made one-sided updates (and is_all_day-only
        # updates) skip the guard because omitted values resolved to None.
        existing = await calendar_service.fetch_event_window(db, event_id, user_id)
        if not existing or not existing.data:
            raise CalendarEventNotFoundError(event_id=event_id)

        # Validate any provided times against the event's effective window —
        # the row already loaded fills in for fields the client did not send,
        # so a partial update cannot sneak an inverted window past the check.
        # Runs whenever ANY of the window-affecting fields is supplied (time
        # OR is_all_day): an is_all_day-only update can still change the
        # window semantics, so it must not skip the guard.
        if (
            request.start_time is not None
            or request.end_time is not None
            or request.is_all_day is not None
        ):
            effective_start = (
                request.start_time
                if request.start_time is not None
                else existing.data.get("start_time")
            )
            effective_end = (
                request.end_time
                if request.end_time is not None
                else existing.data.get("end_time")
            )
            effective_all_day = (
                request.is_all_day
                if request.is_all_day is not None
                else bool(existing.data.get("is_all_day", False))
            )
            if effective_start is not None and effective_end is not None:
                _validate_event_time_window(
                    effective_start, effective_end, effective_all_day
                )

        # Clients resend the whole event, so only a changed outfit is checked.
        if request.outfit_id not in (None, existing.data.get("outfit_id")):
            await _require_owned_outfit(db, request.outfit_id, user_id)

        # A4-11: an explicit null clears description, location or outfit_id.
        update_data = sent_fields(request, CreateEventRequest)

        if not update_data:
            # No fields to update, return existing event
            result = await calendar_service.fetch_event_row(db, event_id)
            event_row = result.data if result else None
            if not event_row:
                raise CalendarEventNotFoundError(event_id=event_id)
            return {"data": {"event": event_row}, "message": "No changes"}

        now = utcnow_iso()
        update_data["updated_at"] = now

        result = await calendar_service.update_event(db, event_id, update_data)
        row = (result.data or [None])[0]
        if not row:
            raise DatabaseError(
                message="Failed to update calendar event",
                operation="update_calendar_event"
            )

        logger.info(
            "Calendar event updated",
            user_id=user_id,
            event_id=event_id
        )
        return {"data": {"event": row}, "message": "Updated"}

    except (CalendarEventNotFoundError, DatabaseError, OutfitNotFoundError, ValidationError):
        raise
    except Exception as e:
        logger.error(
            "Update calendar event error",
            user_id=user_id,
            event_id=event_id,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to update event",
            operation="update_calendar_event"
        )


@router.delete("/events/{event_id}", response_model=Dict[str, Any])
async def delete_calendar_event(
    event_id: str,
    user_id: str = Depends(get_active_user_id),
    db: Client = Depends(get_db),
):
    """Delete a calendar event."""
    try:
        # Verify event exists and belongs to user
        existing = await calendar_service.fetch_owned_event_id(db, event_id, user_id)
        if not existing or not existing.data:
            raise CalendarEventNotFoundError(event_id=event_id)

        # Delete the event
        await calendar_service.delete_event(db, event_id)

        logger.info(
            "Calendar event deleted",
            user_id=user_id,
            event_id=event_id
        )
        return {"data": {"id": event_id}, "message": "Deleted"}

    except CalendarEventNotFoundError:
        raise
    except Exception as e:
        logger.error(
            "Delete calendar event error",
            user_id=user_id,
            event_id=event_id,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to delete event",
            operation="delete_calendar_event"
        )


@router.post("/events/{event_id}/outfit", response_model=Dict[str, Any])
async def assign_outfit_to_event(
    event_id: str,
    request: AssignOutfitRequest,
    user_id: str = Depends(get_active_user_id),
    db: Client = Depends(get_db),
):
    """Assign an outfit to a calendar event."""
    try:
        # Verify event exists and belongs to user
        existing = await calendar_service.fetch_owned_event_for_outfit(db, event_id, user_id)
        if not existing or not existing.data:
            raise CalendarEventNotFoundError(event_id=event_id)

        await _require_owned_outfit(db, request.outfit_id, user_id)

        now = utcnow_iso()
        result = await calendar_service.set_event_outfit(db, event_id, request, now)
        row = (result.data or [None])[0]
        if not row:
            raise DatabaseError(
                message="Failed to assign outfit to event",
                operation="assign_outfit"
            )

        logger.info(
            "Outfit assigned to calendar event",
            user_id=user_id,
            event_id=event_id,
            outfit_id=request.outfit_id
        )
        return {"data": {"id": event_id, "outfit_id": request.outfit_id, "updated_at": now}, "message": "OK"}

    except (CalendarEventNotFoundError, DatabaseError, OutfitNotFoundError):
        raise
    except Exception as e:
        logger.error(
            "Assign outfit error",
            user_id=user_id,
            event_id=event_id,
            outfit_id=request.outfit_id,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to assign outfit",
            operation="assign_outfit"
        )


@router.delete("/events/{event_id}/outfit", response_model=Dict[str, Any])
async def remove_outfit_from_event(
    event_id: str,
    user_id: str = Depends(get_active_user_id),
    db: Client = Depends(get_db),
):
    """Remove outfit assignment from an event."""
    try:
        now = utcnow_iso()
        result = await calendar_service.clear_event_outfit(db, event_id, user_id, now)
        if not result.data:
            raise CalendarEventNotFoundError(event_id=event_id)
        logger.info(
            "Outfit removed from calendar event",
            user_id=user_id,
            event_id=event_id
        )
        return {"data": {"id": event_id, "outfit_id": None, "updated_at": now}, "message": "OK"}
    except CalendarEventNotFoundError:
        raise
    except Exception as e:
        logger.error(
            "Remove outfit error",
            user_id=user_id,
            event_id=event_id,
            error=str(e)
        )
        raise DatabaseError(
            message="Failed to remove outfit",
            operation="remove_outfit"
        )
