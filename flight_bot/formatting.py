from __future__ import annotations

from html import escape

from .models import FlightOption, SearchRequest
from .ranking import RankedResults, observed_deal_label


def minutes_text(minutes: int) -> str:
    hours, mins = divmod(minutes, 60)
    return f"{hours}h {mins:02d}m"


def _option_key(option: FlightOption) -> tuple[str, float]:
    return option.offer_id, option.total_price


def _reason(option: FlightOption, results: RankedResults) -> str:
    reasons = []
    if option is results.best_overall:
        reasons.append("best price/time/convenience balance")
    if option is results.cheapest:
        reasons.append("lowest total fare found")
    if option is results.fastest:
        reasons.append("shortest total travel time")
    if option is results.best_flexible:
        reasons.append("best nearby-date value")
    return "; ".join(reasons) or "strong alternative"


def _flexible_date_lines(
    results: RankedResults, request: SearchRequest
) -> list[str]:
    if not request.flexible_dates or not results.lowest_by_date:
        return []

    cheapest = results.cheapest_travel_date
    cheapest_date = cheapest.legs[0].departure.date()
    requested_option = dict(results.lowest_by_date).get(request.departure_date)
    lines = [
        f"📅 <b>Cheapest travel-day check (±{request.flexible_days} days)</b>"
    ]
    for travel_date, option in results.lowest_by_date:
        marker = " 🏆" if option is cheapest else ""
        ratio = option.total_price / cheapest.total_price
        band = "🟢" if ratio <= 1.05 else "🟡" if ratio <= 1.15 else "🔴"
        lines.append(
            f"{band} {travel_date:%a %b %d}: {option.currency} "
            f"{option.total_price:,.2f}{marker}"
        )
    lines.append(
        f"<b>Best day:</b> {cheapest_date:%A, %B %d} — "
        f"{cheapest.currency} {cheapest.total_price:,.2f}"
    )
    if requested_option:
        savings = requested_option.total_price - cheapest.total_price
        day_difference = (cheapest_date - request.departure_date).days
        if savings > 0.005:
            direction = (
                f"{abs(day_difference)} day(s) "
                f"{'later' if day_difference > 0 else 'earlier'}"
            )
            lines.append(
                f"<b>Potential saving:</b> {cheapest.currency} {savings:,.2f} "
                f"by departing {direction}."
            )
        else:
            lines.append("Your requested departure date is already the cheapest found.")
    else:
        lines.append("No matching fare was returned for the requested departure date.")
    lines.extend(
        [
            "These are live fares for travel dates, not a prediction about which "
            "weekday to purchase.",
            "",
        ]
    )
    return lines


def selected_results(
    results: RankedResults, limit: int = 5, sort_by_stops: bool = False
) -> list[FlightOption]:
    selected: list[FlightOption] = []
    for option in [
        results.best_overall,
        results.cheapest,
        results.fastest,
        results.best_flexible,
        *results.ordered,
    ]:
        if option and option not in selected:
            selected.append(option)
        if len(selected) >= limit:
            break
    if sort_by_stops:
        # Show fewer-stop itineraries first (nonstop at the top) so options
        # are easy to scan and compare, instead of the best-score order they
        # were picked in. Callers that build a numbered message (formatting)
        # and callers that build matching numbered buttons (the booking
        # keyboard) both opt into this so "#1" always means the same option
        # in both places.
        selected = sorted(selected, key=lambda option: (option.stops, option.total_price))
    return selected


def _build_blocks(
    results: RankedResults,
    request: SearchRequest,
    origin_label: str,
    destination_label: str,
    observed_prices: list[float] | None = None,
    search_note: str | None = None,
    limit: int = 5,
) -> list[str]:
    """Build the message as a list of logical blocks (header, flexible-date
    matrix, one per flight option, recommendation) so callers can either join
    them into a single string (``format_results``) or pack them into
    Telegram-sized chunks (``format_results_chunks``)."""
    labels: dict[tuple[str, float], list[str]] = {}
    for label, option in (
        ("Best overall", results.best_overall),
        ("Cheapest", results.cheapest),
        ("Fastest", results.fastest),
        ("Best flexible-date", results.best_flexible),
    ):
        if option:
            labels.setdefault(_option_key(option), []).append(label)

    selected = selected_results(results, limit=limit, sort_by_stops=True)

    blocks: list[str] = []
    divider = "➖➖➖➖➖➖➖➖➖➖➖➖➖➖➖➖➖➖➖➖"

    header_lines = [
        "✈️ <b>Live flight comparison</b>",
        f"{escape(origin_label)} → {escape(destination_label)}",
        f"Prices are total for {request.adults} adult(s), including provider-reported taxes/fees.",
        "",
    ]
    if search_note:
        header_lines.extend([f"🔎 <b>Search strategy:</b> {escape(search_note)}", ""])
    blocks.append("\n".join(header_lines))

    flex_lines = _flexible_date_lines(results, request)
    if flex_lines:
        blocks.append("\n".join(flex_lines))

    for rank, option in enumerate(selected, 1):
        lines: list[str] = []
        if rank > 1:
            lines.append(divider)
        tags = " · ".join(labels.get(_option_key(option), []))
        stop_summary = "Nonstop" if option.stops == 0 else f"{option.stops} stop(s)"
        heading = f"<b>#{rank} — {stop_summary}"
        if tags:
            heading += f" · {escape(tags)}"
        heading += "</b>"
        lines.append(heading)
        airlines = ", ".join(option.airlines)
        lines.append(f"✈️ <b>Airline:</b> {escape(airlines)}")
        lines.append("")
        for index, leg in enumerate(option.legs):
            direction = "Outbound" if index == 0 else "Return"
            route = f"{escape(leg.origin)} → {escape(leg.destination)}"
            times = (
                f"{leg.departure:%a %b %d, %H:%M} → "
                f"{leg.arrival:%a %b %d, %H:%M}"
            )
            stop_text = "Nonstop" if leg.stops == 0 else f"{leg.stops} stop(s)"
            lines.append(f"<b>{direction}:</b> {route}")
            lines.append(
                f"    {times} · {minutes_text(leg.duration_minutes)} · {stop_text}"
            )
            if leg.layovers:
                layover_text = ", ".join(
                    f"{escape(airport)} {minutes_text(minutes)}"
                    for airport, minutes in leg.layovers
                )
                lines.append(f"    <b>Layover(s):</b> {layover_text}")
        lines.append("")
        baggage = (
            f"{option.checked_bags} checked bag(s) shown included"
            if option.checked_bags is not None
            else "not clearly reported—verify before payment"
        )
        carry_on = (
            f"{option.carry_on_bags} carry-on bag(s) shown included"
            if option.carry_on_bags is not None
            else "carry-on allowance not clearly reported"
        )
        lines.append(f"🧳 <b>Baggage:</b> {baggage}; {carry_on}")
        lines.append(
            f"💰 <b>Total:</b> {option.currency} {option.total_price:,.2f} "
            f"({option.currency} {option.total_price / request.adults:,.2f} per traveler)"
        )
        lines.append(f"<b>Source:</b> {option.source} live API")
        lines.append(f"<b>Why:</b> {_reason(option, results)}")
        price_delta = option.total_price - results.cheapest.total_price
        time_saved = results.cheapest.duration_minutes - option.duration_minutes
        if price_delta > 0.005:
            lines.append(
                f"<b>Price context:</b> {option.currency} {price_delta:,.2f} "
                "more than the cheapest option"
            )
            if time_saved >= 30:
                hourly = price_delta / (time_saved / 60)
                lines.append(
                    f"<b>Time tradeoff:</b> saves {minutes_text(time_saved)} for "
                    f"about {option.currency} {hourly:,.2f} per hour saved"
                )
        if observed_prices is not None:
            lines.append(
                f"<b>Observed deal level:</b> "
                f"{escape(observed_deal_label(option.total_price, observed_prices))}"
            )
        if option.warnings:
            warnings = list(dict.fromkeys(option.warnings))
            major = [item for item in warnings if item.startswith("HIGH RISK:")]
            other = [item for item in warnings if item not in major]
            if major:
                lines.append(
                    "🚨 <b>Important itinerary warning:</b> "
                    f"{escape('; '.join(major))}"
                )
            if other:
                lines.append(f"⚠️ {escape('; '.join(other))}")
        lines.append("")
        blocks.append("\n".join(lines))

    blocks.append(
        "\n".join(
            [
                "<b>Recommendation</b>",
                "Options above are sorted by number of stops (nonstop first), not rank. "
                "Book the option tagged Best overall for the best overall balance. Choose "
                "the option tagged Cheapest only if its timing, connections, and baggage "
                "terms work for you; choose Fastest when reduced travel time is worth any "
                "fare difference.",
                "",
                "Fares can change until ticketed. RouteStack is the search source; "
                "the bot revalidates an itinerary before opening RouteStack's hosted "
                "checkout. The bot does not take payment or issue tickets. "
                "Change/cancellation terms and exact bag fees must be verified at checkout.",
            ]
        )
    )
    return blocks


def format_results(
    results: RankedResults,
    request: SearchRequest,
    origin_label: str,
    destination_label: str,
    observed_prices: list[float] | None = None,
    search_note: str | None = None,
    limit: int = 5,
) -> str:
    blocks = _build_blocks(
        results,
        request,
        origin_label,
        destination_label,
        observed_prices=observed_prices,
        search_note=search_note,
        limit=limit,
    )
    return "\n".join(blocks)


# Telegram's hard per-message limit is 4096 characters; stay safely under it
# so formatting/markup quirks never tip a chunk over the edge.
MAX_MESSAGE_CHARS = 4000


def _pack_blocks(blocks: list[str], max_chars: int) -> list[str]:
    """Greedily pack pre-built blocks into chunks no longer than max_chars,
    splitting between blocks whenever possible and falling back to a
    line-level split for the rare block that alone exceeds the limit."""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    def flush() -> None:
        nonlocal current, current_len
        if current:
            chunks.append("\n".join(current))
        current = []
        current_len = 0

    for block in blocks:
        block = block.rstrip("\n")
        if not block:
            continue
        if len(block) > max_chars:
            # Pathological case: a single option/section alone is too long
            # (e.g. many layovers). Split it line by line instead of
            # dropping it.
            flush()
            for line in block.split("\n"):
                if len(line) > max_chars:
                    # Last-resort: even a single line is too long (should
                    # not happen with real flight data). Hard-wrap it so no
                    # chunk ever exceeds max_chars.
                    flush()
                    for start in range(0, len(line), max_chars):
                        chunks.append(line[start : start + max_chars])
                    continue
                addition = len(line) + (1 if current else 0)
                if current and current_len + addition > max_chars:
                    flush()
                    addition = len(line)
                current.append(line)
                current_len += addition
            continue
        addition = len(block) + (1 if current else 0)
        if current and current_len + addition > max_chars:
            flush()
            addition = len(block)
        current.append(block)
        current_len += addition

    flush()
    return chunks or [""]


def format_results_chunks(
    results: RankedResults,
    request: SearchRequest,
    origin_label: str,
    destination_label: str,
    observed_prices: list[float] | None = None,
    search_note: str | None = None,
    limit: int = 5,
    max_chars: int = MAX_MESSAGE_CHARS,
) -> list[str]:
    """Like format_results, but split into a list of messages that each fit
    within Telegram's message-length limit. Splits happen on logical
    boundaries (header / flexible-date matrix / each flight option /
    recommendation) rather than mid-sentence."""
    blocks = _build_blocks(
        results,
        request,
        origin_label,
        destination_label,
        observed_prices=observed_prices,
        search_note=search_note,
        limit=limit,
    )
    return _pack_blocks(blocks, max_chars)
