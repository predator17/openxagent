"""WebSocket pub/sub hub and live ActivityEvent projection for Studio streams."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import TYPE_CHECKING

from openxagent.models.activity import ActivityEvent, ActivityKind
from openxagent.web.errors import CampaignNotFoundError
from openxagent.web.schemas import (
    ActivityLogItem,
    ActivityStreamEvent,
    CampaignDetail,
    EventType,
    PipelineEventItem,
    StreamFrame,
    utc_now_iso,
)

if TYPE_CHECKING:
    from collections.abc import Callable

_MAX_STORED_EVENTS = 500
_MAX_ACTIVITY_LOG_ITEMS = 150
_MAX_LIVE_THINKING_CHARS = 24_000
_WS_QUEUE_MAXSIZE = 512


class CampaignStreamHub:
    """Manages WebSocket subscriber queues and event/activity fan-out per campaign."""

    def __init__(self) -> None:
        """Initialise empty subscriber and thinking-node registries."""
        self.subscribers: dict[str, set[asyncio.Queue[StreamFrame]]] = {}
        self.thinking_node: dict[str, str | None] = {}

    def subscribe(self, thread_id: str, *, exists: bool) -> asyncio.Queue[StreamFrame]:
        """Subscribe a WebSocket client to live events for ``thread_id``."""
        if not exists:
            msg = f"Campaign '{thread_id}' not found"
            raise CampaignNotFoundError(msg)
        queue: asyncio.Queue[StreamFrame] = asyncio.Queue(maxsize=_WS_QUEUE_MAXSIZE)
        self.subscribers.setdefault(thread_id, set()).add(queue)
        return queue

    def unsubscribe(self, thread_id: str, queue: asyncio.Queue[StreamFrame]) -> None:
        """Unsubscribe a WebSocket client queue."""
        subs = self.subscribers.get(thread_id)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                self.subscribers.pop(thread_id, None)

    def drop_thread(self, thread_id: str) -> None:
        """Drop all subscriber queues and thinking tracking for a deleted campaign."""
        self.subscribers.pop(thread_id, None)
        self.thinking_node.pop(thread_id, None)

    def clear(self) -> None:
        """Reset all in-memory stream state on shutdown."""
        self.subscribers.clear()
        self.thinking_node.clear()

    def broadcast_frame(self, thread_id: str, frame: StreamFrame) -> None:
        """Deliver a WebSocket frame to every active subscriber queue for ``thread_id``."""
        for queue in list(self.subscribers.get(thread_id, ())):
            with suppress(asyncio.QueueFull):
                queue.put_nowait(frame)

    def emit_event(
        self,
        campaign: CampaignDetail,
        event_type: EventType,
        *,
        node: str | None = None,
        message: str = "",
        data: dict[str, object] | None = None,
        cost_usd: float | None = None,
        error: str | None = None,
    ) -> PipelineEventItem:
        """Record a pipeline event on ``campaign`` and fan it out to WS subscribers."""
        payload_data: dict[str, object] = dict(data) if data else {}
        resolved_error = error
        if event_type == "error":
            resolved_error = error or message
            payload_data.setdefault("error", resolved_error)
            payload_data.setdefault("message", message or resolved_error)

        event = PipelineEventItem(
            type=event_type,
            node=node,
            message=message,
            timestamp=utc_now_iso(),
            data=payload_data,
            cost_usd=cost_usd,
            error=resolved_error,
        )
        campaign.pipeline_events.append(event)
        if len(campaign.pipeline_events) > _MAX_STORED_EVENTS:
            campaign.pipeline_events = campaign.pipeline_events[-_MAX_STORED_EVENTS:]
        self.broadcast_frame(campaign.thread_id, event)
        return event

    def emit_cost_tick(
        self,
        campaign: CampaignDetail,
        *,
        global_spend_usd: float,
        global_cap_usd: float,
    ) -> PipelineEventItem:
        """Emit a ``cost_tick`` event with consistent ``total_usd``/``cost_usd``/global fields."""
        total = campaign.cost.total_usd
        return self.emit_event(
            campaign,
            "cost_tick",
            message=f"Spend ${total:.4f}",
            cost_usd=total,
            data={
                "total_usd": total,
                "cost_usd": total,
                "cap_usd": campaign.cost.cap_usd,
                "global_spend_usd": global_spend_usd,
                "global_cap_usd": global_cap_usd,
            },
        )

    def emit_error(
        self,
        campaign: CampaignDetail,
        error_message: str,
        *,
        node: str | None = None,
        data: dict[str, object] | None = None,
    ) -> PipelineEventItem:
        """Emit an ``error`` event with consistent ``message`` and ``error`` fields."""
        return self.emit_event(
            campaign,
            "error",
            node=node,
            message=error_message,
            error=error_message,
            data=data,
        )

    def handle_activity_event(
        self,
        campaign: CampaignDetail,
        event: ActivityEvent,
        *,
        on_llm_done: Callable[[CampaignDetail], None] | None = None,
    ) -> None:
        """Project a live ``ActivityEvent`` onto ``campaign`` and fan it out over WS."""
        node = event.node or campaign.active_node
        meta: dict[str, object] = dict(event.meta)
        if meta.get("x_search_degraded"):
            campaign.x_search_degraded = True

        if event.kind == "thinking_delta":
            prev_node = self.thinking_node.get(campaign.thread_id)
            if node is not None and prev_node is not None and prev_node != node:
                campaign.live_thinking = ""
            if node is not None:
                self.thinking_node[campaign.thread_id] = node
            if event.delta:
                combined = campaign.live_thinking + event.delta
                if len(combined) > _MAX_LIVE_THINKING_CHARS:
                    combined = combined[-_MAX_LIVE_THINKING_CHARS:]
                campaign.live_thinking = combined
            frame = ActivityStreamEvent(
                type="thinking_delta",
                node=node,
                title=event.title,
                detail=event.detail,
                delta=event.delta,
                message=event.title,
                meta=meta,
                data={
                    "delta": event.delta,
                    "title": event.title,
                    "detail": event.detail,
                    "meta": meta,
                },
                timestamp=event.timestamp,
            )
            self.broadcast_frame(campaign.thread_id, frame)
            return

        if event.kind == "token_delta":
            frame = ActivityStreamEvent(
                type="token_delta",
                node=node,
                title=event.title,
                detail=event.detail,
                delta=event.delta,
                message=event.title,
                meta=meta,
                data={
                    "delta": event.delta,
                    "title": event.title,
                    "detail": event.detail,
                    "meta": meta,
                },
                timestamp=event.timestamp,
            )
            self.broadcast_frame(campaign.thread_id, frame)
            return

        log_item = ActivityLogItem(
            kind=event.kind,
            node=node,
            title=event.title,
            detail=event.detail,
            meta=meta,
            timestamp=event.timestamp,
        )
        campaign.activity_log.append(log_item)
        if len(campaign.activity_log) > _MAX_ACTIVITY_LOG_ITEMS:
            campaign.activity_log = campaign.activity_log[-_MAX_ACTIVITY_LOG_ITEMS:]

        frame = ActivityStreamEvent(
            type=event.kind,
            node=node,
            title=event.title,
            detail=event.detail,
            delta="",
            message=event.title,
            meta=meta,
            data={
                "title": event.title,
                "detail": event.detail,
                "meta": meta,
                "x_search_degraded": campaign.x_search_degraded,
            },
            timestamp=event.timestamp,
        )
        self.broadcast_frame(campaign.thread_id, frame)

        if event.kind == "llm_done" and on_llm_done is not None:
            with suppress(Exception):
                on_llm_done(campaign)

    def record_activity(
        self,
        campaign: CampaignDetail,
        kind: ActivityKind,
        title: str,
        *,
        node: str | None = None,
        detail: str = "",
        meta: dict[str, object] | None = None,
        on_llm_done: Callable[[CampaignDetail], None] | None = None,
    ) -> None:
        """Create and broadcast an ``ActivityEvent`` directly from the web backend."""
        event = ActivityEvent(
            kind=kind,
            node=node,
            title=title,
            detail=detail,
            meta=dict(meta) if meta else {},
            timestamp=utc_now_iso(),
        )
        self.handle_activity_event(campaign, event, on_llm_done=on_llm_done)

    def make_activity_callback(
        self,
        campaign: CampaignDetail,
        *,
        on_llm_done: Callable[[CampaignDetail], None] | None = None,
    ) -> Callable[[ActivityEvent], None]:
        """Return a listener callback binding incoming ``ActivityEvent``s to ``campaign``."""

        def _on_activity(event: ActivityEvent) -> None:
            self.handle_activity_event(campaign, event, on_llm_done=on_llm_done)

        return _on_activity
