from datetime import date, datetime, timedelta

from flight_bot.formatting import (
    MAX_MESSAGE_CHARS,
    format_results,
    format_results_chunks,
    selected_results,
)
from flight_bot.models import Cabin, FlightOption, Leg, SearchRequest
from flight_bot.ranking import rank_flights


def option(identifier: str, price: float, minutes: int) -> FlightOption:
    return FlightOption(
        offer_id=identifier,
        airlines=("Test Air",),
        airline_codes=("TA",),
        legs=(
            Leg(
                origin="JFK",
                destination="LAX",
                departure=datetime(2026, 11, 6, 8),
                arrival=datetime(2026, 11, 6, 11),
                duration_minutes=minutes,
                stops=0,
            ),
        ),
        total_price=price,
        currency="USD",
        checked_bags=1,
        booking_payload={"id": identifier},
    )


def option_with_stops(identifier: str, price: float, stops: int) -> FlightOption:
    return FlightOption(
        offer_id=identifier,
        airlines=("Test Air",),
        airline_codes=("TA",),
        legs=(
            Leg(
                origin="JFK",
                destination="LAX",
                departure=datetime(2026, 11, 6, 8),
                arrival=datetime(2026, 11, 6, 11),
                duration_minutes=240,
                stops=stops,
            ),
        ),
        total_price=price,
        currency="USD",
        checked_bags=1,
        booking_payload={"id": identifier},
    )


def request() -> SearchRequest:
    return SearchRequest(
        origin="JFK",
        destination="LAX",
        departure_date=date(2026, 11, 6),
        return_date=None,
        adults=1,
        cabin=Cabin.ECONOMY,
        flexible_dates=True,
        nearby_airports=False,
        checked_bags=0,
    )


def test_results_include_three_distinct_recommendations_and_safety_notice() -> None:
    results = rank_flights(
        [
            option("cheap", 100, 400),
            option("fast", 250, 180),
            option("balanced", 160, 240),
        ],
        request(),
    )
    assert results is not None
    selected = selected_results(results, limit=3)
    assert len(selected) == 3
    assert len({item.offer_id for item in selected}) == 3

    message = format_results(results, request(), "New York", "Los Angeles")
    assert "Best overall" in message
    assert "Cheapest" in message
    assert "Fastest" in message
    assert "Cheapest travel-day check" in message
    assert "Best day:" in message
    assert "does not take payment or issue tickets" in message


def test_results_are_sorted_by_stops_not_score() -> None:
    # The 2-stop option is cheapest (and therefore would normally be ranked
    # first/"best"), but the displayed order should put nonstop first so
    # options are easy to scan, with the booking keyboard's numbering (via
    # selected_results(..., sort_by_stops=True)) matching it.
    two_stop_cheap = option_with_stops("two-stop", price=120, stops=2)
    one_stop_mid = option_with_stops("one-stop", price=160, stops=1)
    nonstop_expensive = option_with_stops("nonstop", price=220, stops=0)
    results = rank_flights([two_stop_cheap, one_stop_mid, nonstop_expensive], request())
    assert results is not None

    selected = selected_results(results, limit=3, sort_by_stops=True)
    assert [item.offer_id for item in selected] == ["nonstop", "one-stop", "two-stop"]

    message = format_results(results, request(), "New York", "Los Angeles")
    assert message.index("#1") < message.index("#2") < message.index("#3")
    assert message.index("Nonstop") < message.index("1 stop(s)") < message.index(
        "2 stop(s)"
    )
    # Options are visually separated.
    assert "➖" in message


def international_multi_leg_option(
    identifier: str, price: float, departure_date: date
) -> FlightOption:
    """A long, multi-leg international round trip with layovers -- the kind
    of itinerary that, multiplied across several options plus a flexible
    date matrix, can push a single Telegram message past its 4096 character
    limit."""
    outbound_depart = datetime.combine(departure_date, datetime.min.time()) + timedelta(
        hours=6
    )
    return FlightOption(
        offer_id=identifier,
        airlines=("Test Airways", "Partner Air International", "Connect Air"),
        airline_codes=("TA", "PA", "CA"),
        legs=(
            Leg(
                origin="JFK",
                destination="LHR",
                departure=outbound_depart,
                arrival=outbound_depart + timedelta(hours=7),
                duration_minutes=420,
                stops=1,
                layovers=(("BOS", 95),),
            ),
            Leg(
                origin="LHR",
                destination="SIN",
                departure=outbound_depart + timedelta(hours=10),
                arrival=outbound_depart + timedelta(hours=23),
                duration_minutes=780,
                stops=2,
                layovers=(("DXB", 150), ("BOM", 110)),
            ),
        ),
        total_price=price,
        currency="USD",
        checked_bags=2,
        carry_on_bags=1,
        booking_payload={"id": identifier},
        warnings=[
            "Long 2h 30m layover at DXB",
            "Only 1 carry-on bag(s) shown as included",
        ],
    )


def flexible_international_request() -> SearchRequest:
    return SearchRequest(
        origin="JFK",
        destination="SIN",
        departure_date=date(2026, 12, 10),
        return_date=None,
        adults=2,
        cabin=Cabin.BUSINESS,
        flexible_dates=True,
        nearby_airports=False,
        checked_bags=2,
        flexible_days=3,
    )


def test_long_multi_leg_results_split_into_chunks_under_telegram_limit() -> None:
    req = flexible_international_request()
    offers = [
        international_multi_leg_option(
            f"intl-{shift}",
            price=1800 + shift * 37.5,
            departure_date=req.departure_date + timedelta(days=shift),
        )
        for shift in range(-2, 3)
    ]
    results = rank_flights(offers, req)
    assert results is not None

    full_message = format_results(results, req, "New York", "Singapore")
    # Sanity check that this itinerary is actually long enough to need
    # splitting -- otherwise the test would pass trivially.
    assert len(full_message) > 4096

    chunks = format_results_chunks(results, req, "New York", "Singapore")
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= MAX_MESSAGE_CHARS
        assert len(chunk) <= 4096

    # Splits happen on logical boundaries, not mid-tag: every chunk's HTML
    # bold tags are balanced, and nothing is duplicated or lost outright.
    for chunk in chunks:
        assert chunk.count("<b>") == chunk.count("</b>")
    joined = "\n".join(chunks)
    assert "Cheapest travel-day check" in joined
    assert joined.count("<b>Recommendation</b>") == 1
    assert "does not take payment or issue tickets" in joined


def test_leg_origin_destination_and_layover_airports_are_escaped() -> None:
    malicious = FlightOption(
        offer_id="xss",
        airlines=("<script>alert(1)</script>",),
        airline_codes=("XX",),
        legs=(
            Leg(
                origin="<b>JFK</b>",
                destination="LA&X",
                departure=datetime(2026, 11, 6, 8),
                arrival=datetime(2026, 11, 6, 11),
                duration_minutes=300,
                stops=1,
                layovers=(("<i>DEN</i>", 90),),
            ),
        ),
        total_price=100,
        currency="USD",
        checked_bags=1,
        booking_payload={"id": "xss"},
    )
    results = rank_flights([malicious], request())
    assert results is not None
    message = format_results(results, request(), "New York", "Los Angeles")
    assert "<b>JFK</b>" not in message
    assert "<script>" not in message
    assert "LA&X" not in message
    assert "<i>DEN</i>" not in message
    assert "&lt;b&gt;JFK&lt;/b&gt;" in message
    assert "LA&amp;X" in message
    assert "&lt;i&gt;DEN&lt;/i&gt;" in message
