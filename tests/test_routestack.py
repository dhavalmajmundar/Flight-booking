import asyncio
from datetime import date, datetime, timedelta

from flight_bot.config import Settings
from flight_bot.models import Cabin, FlightOption, Leg, SearchRequest
from flight_bot.routestack import RouteStackClient


def settings() -> Settings:
    return Settings(
        telegram_bot_token="123456:test",
        routestack_api_key="public-key",
        routestack_api_secret="private-secret",
    )


def test_signed_auth_body_contains_valid_fields() -> None:
    client = RouteStackClient(settings())
    body = client._signed_auth_body()
    assert body["apiKey"] == "public-key"
    assert isinstance(body["timestamp"], int)
    assert body["nonce"]
    assert body["hmac"]


def test_parse_one_way_offer() -> None:
    raw = {
        "fareSourceCode": "fare-1",
        "stops": 1,
        "showOurprice": 215.50,
        "flights": [
            {
                "departure": "JFK",
                "arrival": "ORD",
                "departureTime": "2026-09-15T08:00:00",
                "arrivalTime": "2026-09-15T09:30:00",
                "airline": "Example Air",
                "flightCode": "EA",
            },
            {
                "departure": "ORD",
                "arrival": "LAX",
                "departureTime": "2026-09-15T10:30:00",
                "arrivalTime": "2026-09-15T13:00:00",
                "airline": "Example Air",
                "flightCode": "EA",
            },
        ],
    }
    option = RouteStackClient._parse_offer(
        raw, "USD", 0, "JFK", "LAX", False
    )
    assert option is not None
    assert option.total_price == 215.50
    assert option.legs[0].stops == 1
    assert option.legs[0].layovers == (("ORD", 60),)
    assert option.source == "RouteStack"
    assert option.booking_payload == raw


def test_parse_offer_detects_airport_change_overnight_and_self_transfer() -> None:
    raw = {
        "fareSourceCode": "fare-risky",
        "showOurprice": 150,
        "selfTransfer": True,
        "flights": [
            {
                "departure": "JFK",
                "arrival": "LGA",
                "departureTime": "2026-09-15T20:00:00",
                "arrivalTime": "2026-09-15T22:00:00",
            },
            {
                "departure": "EWR",
                "arrival": "LAX",
                "departureTime": "2026-09-16T08:00:00",
                "arrivalTime": "2026-09-16T11:00:00",
            },
        ],
    }
    option = RouteStackClient._parse_offer(
        raw, "USD", 0, "JFK", "LAX", False
    )
    assert option is not None
    assert option.self_transfer is True
    assert option.legs[0].airport_changes == (("LGA", "EWR", 600),)
    assert option.legs[0].overnight_layovers == ("LGA",)


def test_parse_round_trip_offer() -> None:
    raw = {
        "id": "roundtrip",
        "totalFare": "499.00",
        "flights": [
            {
                "departure": "JFK",
                "arrival": "LAX",
                "departureTime": "2026-09-15T08:00:00",
                "arrivalTime": "2026-09-15T11:00:00",
            },
            {
                "departure": "LAX",
                "arrival": "JFK",
                "departureTime": "2026-09-20T12:00:00",
                "arrivalTime": "2026-09-20T20:00:00",
            },
        ],
    }
    option = RouteStackClient._parse_offer(
        raw, "USD", 0, "JFK", "LAX", True
    )
    assert option is not None
    assert len(option.legs) == 2
    assert option.legs[1].destination == "JFK"


def test_create_checkout_url_revalidates_before_handoff() -> None:
    client = RouteStackClient(settings())
    calls: list[tuple[str, dict]] = []

    async def fake_post(path: str, body: dict) -> dict:
        calls.append((path, body))
        if path.endswith("/revalidate"):
            return {"revalidate": {"fresh": True}}
        return {"success": True, "url": "https://evolve.routestack.ai/checkout"}

    client._post = fake_post  # type: ignore[method-assign]
    option = FlightOption(
        offer_id="fare-1",
        airlines=("Test Air",),
        airline_codes=("TA",),
        legs=(
            Leg(
                origin="JFK",
                destination="LAX",
                departure=datetime(2026, 11, 6, 8),
                arrival=datetime(2026, 11, 6, 11),
                duration_minutes=180,
                stops=0,
            ),
        ),
        total_price=250,
        currency="USD",
        checked_bags=1,
        booking_payload={"fareSourceCode": "fare-1"},
        search_filter={"adults": 1},
    )
    request = SearchRequest(
        origin="JFK",
        destination="LAX",
        departure_date=date(2026, 11, 6),
        return_date=None,
        adults=1,
        cabin=Cabin.ECONOMY,
        flexible_dates=False,
        nearby_airports=False,
        checked_bags=0,
    )

    url = asyncio.run(client.create_checkout_url(option, request))

    assert url == "https://evolve.routestack.ai/checkout"
    assert calls[0][0] == "/mcp/flight/revalidate"
    assert calls[0][1]["fareSourceCode"] == "fare-1"
    assert calls[1][0] == "/mcp/flight/get-payment-url"
    assert calls[1][1]["flight"] == {"fresh": True}
    asyncio.run(client.close())


def test_identical_search_uses_short_lived_cache() -> None:
    client = RouteStackClient(settings())
    calls = 0

    async def fake_post(path: str, body: dict) -> dict:
        nonlocal calls
        calls += 1
        return {
            "currency": "USD",
            "result": [
                {
                    "fareSourceCode": "cached-fare",
                    "showOurprice": 200,
                    "flights": [
                        {
                            "departure": "JFK",
                            "arrival": "LAX",
                            "departureTime": "2026-11-06T08:00:00",
                            "arrivalTime": "2026-11-06T11:00:00",
                        }
                    ],
                }
            ],
        }

    client._post = fake_post  # type: ignore[method-assign]
    search_request = SearchRequest(
        origin="JFK",
        destination="LAX",
        departure_date=date(2026, 11, 6),
        return_date=None,
        adults=1,
        cabin=Cabin.ECONOMY,
        flexible_dates=False,
        nearby_airports=False,
        checked_bags=0,
    )

    async def run_twice() -> tuple[list[FlightOption], list[FlightOption]]:
        first = await client._search_dates(
            search_request, "JFK", "LAX", date(2026, 11, 6), None
        )
        second = await client._search_dates(
            search_request, "JFK", "LAX", date(2026, 11, 6), None
        )
        await client.close()
        return first, second

    first, second = asyncio.run(run_twice())
    assert calls == 1
    assert first[0].offer_id == second[0].offer_id
    assert any("cached fare" in warning.lower() for warning in second[0].warnings)


def test_auto_nearby_is_on_domestic_and_off_international() -> None:
    async def run_route(destination: str, destination_country: str) -> SearchRequest:
        client = RouteStackClient(settings())

        async def fake_resolve(query: str, find_alternatives: bool = False):
            if query == "JFK":
                alternatives = ["EWR"] if find_alternatives else []
                return "JFK", "New York JFK", alternatives, "US"
            return destination, destination, [], destination_country

        async def fake_search_dates(*args, **kwargs):
            return []

        client.resolve_location = fake_resolve  # type: ignore[method-assign]
        client._search_dates = fake_search_dates  # type: ignore[method-assign]
        search_request = SearchRequest(
            origin="JFK",
            destination=destination,
            departure_date=date(2026, 11, 6),
            return_date=date(2026, 11, 13),
            adults=1,
            cabin=Cabin.ECONOMY,
            flexible_dates=False,
            nearby_airports=False,
            checked_bags=0,
            auto_nearby=True,
        )
        await client.search(search_request)
        await client.close()
        return search_request

    domestic = asyncio.run(run_route("LAX", "US"))
    international = asyncio.run(run_route("LHR", "GB"))
    assert domestic.nearby_airports is True
    assert international.nearby_airports is False


def test_custom_flexible_day_range_controls_search_count() -> None:
    async def run() -> int:
        client = RouteStackClient(settings())
        calls = 0

        async def fake_resolve(query: str, find_alternatives: bool = False):
            return query, query, [], "US"

        async def fake_search_dates(*args, **kwargs):
            nonlocal calls
            calls += 1
            return []

        client.resolve_location = fake_resolve  # type: ignore[method-assign]
        client._search_dates = fake_search_dates  # type: ignore[method-assign]
        request = SearchRequest(
            origin="JFK",
            destination="LAX",
            departure_date=date(2026, 11, 6),
            return_date=date(2026, 11, 13),
            adults=4,
            cabin=Cabin.ECONOMY,
            flexible_dates=True,
            flexible_days=2,
            nearby_airports=False,
            checked_bags=0,
        )
        await client.search(request)
        await client.close()
        return calls

    assert asyncio.run(run()) == 5


def test_smart_checked_bags_do_not_override_carry_on_choice() -> None:
    async def run() -> SearchRequest:
        client = RouteStackClient(settings())

        async def fake_resolve(query: str, find_alternatives: bool = False):
            return query, query, [], "US"

        async def fake_search_dates(*args, **kwargs):
            return []

        client.resolve_location = fake_resolve  # type: ignore[method-assign]
        client._search_dates = fake_search_dates  # type: ignore[method-assign]
        request = SearchRequest(
            origin="JFK",
            destination="LAX",
            departure_date=date(2026, 11, 6),
            return_date=None,
            adults=4,
            cabin=Cabin.ECONOMY,
            flexible_dates=False,
            nearby_airports=False,
            checked_bags=2,
            carry_on_bags=2,
            auto_baggage=True,
        )
        await client.search(request)
        await client.close()
        return request

    request = asyncio.run(run())
    assert request.checked_bags == 0
    assert request.carry_on_bags == 2


def test_search_timeout_handling() -> None:
    import pytest
    import httpx
    from flight_bot.routestack import FlightSearchError

    async def run():
        client = RouteStackClient(settings())

        async def fake_resolve(query: str, find_alternatives: bool = False):
            return query, query, [], "US"

        async def fake_search_dates(*args, **kwargs):
            raise httpx.ReadTimeout("Request timed out")

        client.resolve_location = fake_resolve  # type: ignore[method-assign]
        client._search_dates = fake_search_dates  # type: ignore[method-assign]
        request = SearchRequest(
            origin="JFK",
            destination="LAX",
            departure_date=date(2026, 11, 6),
            return_date=None,
            adults=4,
            cabin=Cabin.ECONOMY,
            flexible_dates=False,
            nearby_airports=False,
            checked_bags=0,
        )
        with pytest.raises(FlightSearchError) as exc_info:
            await client.search(request)
        assert "timed out" in str(exc_info.value)
        await client.close()

    asyncio.run(run())


def test_search_dates_wraps_timeout_and_network_errors() -> None:
    import httpx
    import pytest
    from flight_bot.routestack import FlightSearchError

    async def run():
        client = RouteStackClient(settings())
        request = SearchRequest(
            origin="JFK",
            destination="LAX",
            departure_date=date(2026, 11, 6),
            return_date=None,
            adults=1,
            cabin=Cabin.ECONOMY,
            flexible_dates=False,
            nearby_airports=False,
            checked_bags=0,
        )

        async def timeout_post(path: str, body: dict) -> dict:
            raise httpx.ConnectTimeout("timed out connecting")

        client._post = timeout_post  # type: ignore[method-assign]
        with pytest.raises(FlightSearchError) as timeout_exc:
            await client._search_dates(request, "JFK", "LAX", date(2026, 11, 6), None)
        assert "timed out" in str(timeout_exc.value)
        assert "JFK->LAX" in str(timeout_exc.value)

        async def network_error_post(path: str, body: dict) -> dict:
            raise httpx.ConnectError("connection refused")

        client._post = network_error_post  # type: ignore[method-assign]
        with pytest.raises(FlightSearchError) as network_exc:
            await client._search_dates(request, "JFK", "LAX", date(2026, 11, 6), None)
        assert "network error" in str(network_exc.value)

        await client.close()

    asyncio.run(run())


def test_partial_date_failures_still_return_ranked_results() -> None:
    import httpx

    # Anchor to today (plus a safety margin) rather than a hardcoded date so
    # this test keeps exercising the ±flexible_days window regardless of
    # when it is run -- a fixed past date would be filtered out by search()
    # before _search_dates is ever called.
    departure_date = date.today() + timedelta(days=30)

    async def run() -> list[FlightOption]:
        client = RouteStackClient(settings())

        async def fake_resolve(query: str, find_alternatives: bool = False):
            return query, query, [], "US"

        async def fake_search_dates(
            request: SearchRequest,
            origin: str,
            destination: str,
            departure: date,
            returning: date | None,
        ) -> list[FlightOption]:
            # Fail the two earliest shifted dates (simulating a provider
            # timeout/network blip on those requests) but succeed on the
            # rest, so 5 of 7 dates succeed overall.
            if departure <= departure_date - timedelta(days=2):
                raise httpx.ReadTimeout("Request timed out")
            return [
                FlightOption(
                    offer_id=f"offer-{departure.isoformat()}",
                    airlines=("Example Air",),
                    airline_codes=("EA",),
                    legs=(
                        Leg(
                            origin=origin,
                            destination=destination,
                            departure=datetime.combine(departure, datetime.min.time()),
                            arrival=datetime.combine(departure, datetime.min.time()),
                            duration_minutes=180,
                            stops=0,
                        ),
                    ),
                    total_price=200,
                    currency="USD",
                    checked_bags=1,
                )
            ]

        client.resolve_location = fake_resolve  # type: ignore[method-assign]
        client._search_dates = fake_search_dates  # type: ignore[method-assign]
        request = SearchRequest(
            origin="JFK",
            destination="LAX",
            departure_date=departure_date,
            return_date=None,
            adults=1,
            cabin=Cabin.ECONOMY,
            flexible_dates=True,
            flexible_days=3,
            nearby_airports=False,
            checked_bags=0,
        )
        offers, _, _ = await client.search(request)
        await client.close()
        return offers

    offers = asyncio.run(run())
    # 7 shifted dates requested (±3 days), 2 fail -- the search must still
    # return the 5 that succeeded instead of raising/dropping everything.
    assert len(offers) == 5


def test_search_keeps_over_budget_offers_for_warning_and_comparison() -> None:
    async def run():
        client = RouteStackClient(settings())

        async def fake_resolve(query: str, find_alternatives: bool = False):
            return query, query, [], "US"

        expensive = FlightOption(
            offer_id="over-budget",
            airlines=("Example Air",),
            airline_codes=("EA",),
            legs=(
                Leg(
                    origin="JFK",
                    destination="LAX",
                    departure=datetime(2026, 11, 6, 8),
                    arrival=datetime(2026, 11, 6, 11),
                    duration_minutes=180,
                    stops=0,
                ),
            ),
            total_price=900,
            currency="USD",
            checked_bags=1,
        )

        async def fake_search_dates(*args, **kwargs):
            return [expensive]

        client.resolve_location = fake_resolve  # type: ignore[method-assign]
        client._search_dates = fake_search_dates  # type: ignore[method-assign]
        request = SearchRequest(
            origin="JFK",
            destination="LAX",
            departure_date=date(2026, 11, 6),
            return_date=None,
            adults=1,
            cabin=Cabin.ECONOMY,
            flexible_dates=False,
            nearby_airports=False,
            checked_bags=0,
            max_budget=500,
        )
        offers, _, _ = await client.search(request)
        assert offers == [expensive]
        await client.close()

    asyncio.run(run())
