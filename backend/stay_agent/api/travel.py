"""Place-nearby and hotel-travel routes (BE2 / S12.34)."""
from __future__ import annotations

from fastapi.responses import JSONResponse
from pydantic import ValidationError

from ..contracts import (
    NearbyExploreRequest,
    NearbyExploreResponse,
    NearbyIdentityConfirmRequest,
    NearbyIdentityResponse,
    NearbyIdentityRevokeRequest,
    NearbyIdentityStatusRequest,
    NearbyResolveRequest,
    NearbyResolveResponse,
    NearbyWalkRequest,
    NearbyWalkResponse,
    ParallelNearbyExploreRequest,
    ParallelNearbyExploreResponse,
    SearchInput,
    TravelPlaceRequest,
    TravelPlacesResponse,
    TravelRouteRequest,
    TravelRouteResponse,
)
from ..decision import build_route_assessment
from ..http_boundary import error_response
from ..storage import SessionError


def register_travel_routes(app, ctx) -> None:
    nearby = ctx.nearby
    sessions = ctx.sessions
    parallel = ctx.parallel
    travel = ctx.travel
    offline_demo = ctx.offline_demo

    @app.post("/api/places/resolve", response_model=NearbyResolveResponse)
    def resolve_nearby_place(request: NearbyResolveRequest):
        if offline_demo:
            return error_response(
                "OFFLINE_DEMO_UNSUPPORTED",
                "离线夹具不包含真实地点解析；没有调用地图来源。", 503,
            )
        return nearby.resolve(request)

    @app.post("/api/places/nearby", response_model=NearbyExploreResponse)
    def explore_nearby(request: NearbyExploreRequest):
        if offline_demo:
            return error_response(
                "OFFLINE_DEMO_UNSUPPORTED",
                "离线夹具不包含周边真实地点；没有调用地图来源。", 503,
            )
        return nearby.explore(request, sessions)

    @app.post("/api/places/nearby/parallel", response_model=ParallelNearbyExploreResponse)
    def explore_parallel_nearby(request: ParallelNearbyExploreRequest):
        if parallel is None:
            return error_response("SOURCE_WORKFLOW_UNAVAILABLE", "当前模式未启用三家并行查询。", 503)
        ids = parallel.nearby_requests(request.operation_id)
        if request.request_id is not None and request.request_id not in ids:
            return error_response("SEARCH_NOT_FOUND", "住宿会话不属于本次并行查询。", 404)
        return nearby.explore(request, sessions, recommendation_requests=ids)

    @app.post("/api/places/walk", response_model=NearbyWalkResponse)
    def walk_nearby(request: NearbyWalkRequest):
        if offline_demo:
            return error_response(
                "OFFLINE_DEMO_UNSUPPORTED",
                "离线夹具不包含真实步行路线；没有调用地图来源。", 503,
            )
        return nearby.walk(request)

    def local_identity(request, action):
        if offline_demo:
            return error_response("OFFLINE_DEMO_UNSUPPORTED", "离线夹具不提供同店身份确认。", 503)
        result = nearby.identity(request, sessions, action)
        if result["status"] == "unavailable":
            payload = NearbyIdentityResponse.model_validate(result).model_dump(mode="json")
            code = result["error"].code
            status = (410 if code in {"CONTEXT_EXPIRED", "SOURCE_SESSION_MISSING"} else
                      404 if code == "CONTEXT_NOT_FOUND" else 503 if code == "BUSY" else 409)
            return JSONResponse(payload, status_code=status)
        return result

    @app.post("/api/places/identity/status", response_model=NearbyIdentityResponse)
    def nearby_identity_status(request: NearbyIdentityStatusRequest):
        return local_identity(request, "status")

    @app.post("/api/places/identity/confirm", response_model=NearbyIdentityResponse)
    def nearby_identity_confirm(request: NearbyIdentityConfirmRequest):
        return local_identity(request, "confirm")

    @app.post("/api/places/identity/revoke", response_model=NearbyIdentityResponse)
    def nearby_identity_revoke(request: NearbyIdentityRevokeRequest):
        return local_identity(request, "revoke")

    def travel_member(hotel_id, request_id):
        if not 0 < hotel_id < 2**31:
            raise SessionError("INVALID_HOTEL_ID")
        if request_id.startswith("flyai:"):
            if parallel is None:
                raise SessionError("SEARCH_EXPIRED")
            return parallel.discovery_hotel(request_id.removeprefix("flyai:"), hotel_id)
        saved = sessions.load(request_id, hotel_id)
        try:
            return SearchInput.model_validate(saved), sessions.hotel(request_id, hotel_id)
        except ValidationError:
            raise SessionError("SEARCH_EXPIRED") from None

    @app.post("/api/hotels/{hotel_id}/travel/places", response_model=TravelPlacesResponse)
    def travel_places(hotel_id: int, request: TravelPlaceRequest):
        query, hotel = travel_member(hotel_id, request.request_id)
        return travel.places(hotel_id, hotel, query, request)

    @app.post("/api/hotels/{hotel_id}/travel/route", response_model=TravelRouteResponse)
    def travel_route(hotel_id: int, request: TravelRouteRequest):
        travel_member(hotel_id, request.request_id)
        result = travel.route(hotel_id, request)
        result.return_trip = build_route_assessment(result)
        return result
