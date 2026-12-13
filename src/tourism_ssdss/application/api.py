"""HTTP API for starting and retrieving suitability evaluations."""

from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

from tourism_ssdss.application.catalogue import DS_ID_PATTERN, MODELS, Division, load_divisions
from tourism_ssdss.application.jobs import JobStore
from tourism_ssdss.application.published import PublishedResults
from tourism_ssdss.application.rank_explanation import comparison_division, explain_comparison, factor_breakdown
from tourism_ssdss.application.settings import boundary_path, required_env, results_root


CACHE_PUBLISHED = "private, max-age=3600"


class EvaluationRequest(BaseModel):
    ds_id: str = Field(pattern=DS_ID_PATTERN)
    business_category: str = Field(min_length=1, max_length=80)


def create_app(
    store: JobStore | None = None,
    catalogue_loader: Callable[[], dict[str, Division]] | None = None,
    published: PublishedResults | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(api: FastAPI):
        api.state.jobs = store if store is not None else JobStore(required_env("DSS_JOBS_DSN"))
        api.state.divisions = catalogue_loader() if catalogue_loader else load_divisions(boundary_path(3))
        api.state.published = published if published is not None else PublishedResults(results_root())
        yield

    api = FastAPI(title="Tourism SME Suitability API", lifespan=lifespan)

    @api.exception_handler(psycopg.Error)
    async def database_unavailable(request: Request, exc: psycopg.Error):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=503, content={"detail": "The evaluation database is unavailable."})

    @api.get("/api/ds-divisions")
    def divisions(request: Request):
        ordered = sorted(request.app.state.divisions.values(), key=lambda item: (item.district, item.name, item.ds_id))
        return [asdict(item) for item in ordered]

    @api.get("/api/business-categories")
    def categories():
        return [{"id": model.business_category, "label": model.business_category} for model in MODELS.values()]

    @api.post("/api/evaluations", status_code=202)
    def start_evaluation(body: EvaluationRequest, request: Request, response: Response):
        division = request.app.state.divisions.get(body.ds_id)
        if division is None:
            raise HTTPException(422, "Select a DS division from the catalogue.")
        model = MODELS.get(body.business_category)
        if model is None:
            raise HTTPException(422, "The selected business category is unavailable.")
        job = request.app.state.jobs.enqueue(division, model)
        response.headers["Location"] = f"/api/evaluations/{job['id']}"
        return job

    @api.get("/api/evaluations/{evaluation_id}")
    def evaluation(evaluation_id: UUID, request: Request, response: Response):
        job = request.app.state.jobs.get(evaluation_id)
        if job is None:
            raise HTTPException(404, "Evaluation not found.")
        response.headers["Cache-Control"] = "no-store"
        if job["status"] == "collecting":
            return {**job, "progress": request.app.state.published.collection_progress(evaluation_id)}
        return job

    @api.get("/api/evaluations/{evaluation_id}/results")
    def results(evaluation_id: UUID, request: Request, response: Response):
        summary = request.app.state.published.summary(evaluation_id)
        if summary is not None:
            response.headers["Cache-Control"] = CACHE_PUBLISHED
            return summary

        job = request.app.state.jobs.get(evaluation_id, include_result=True)
        if job is None:
            raise HTTPException(404, "Evaluation not found.")
        if job["status"] != "completed":
            raise HTTPException(409, "This evaluation has no completed result.")
        response.headers["Cache-Control"] = "no-store"
        return {**job["result"], "ds_name": job["ds_name"], "district": job["district"], "has_gn_details": False}

    @api.get("/api/evaluations/{evaluation_id}/results/divisions/{gn_id}")
    def gn_detail(evaluation_id: UUID, gn_id: str, request: Request, response: Response):
        published = request.app.state.published
        detail = published.gn_detail(evaluation_id, gn_id)
        if detail is not None:
            response.headers["Cache-Control"] = CACHE_PUBLISHED
            summary = published.summary(evaluation_id)
            peer = comparison_division(summary["divisions"], gn_id) if summary is not None else None
            other = published.gn_detail(evaluation_id, peer["gn_id"]) if peer is not None else None
            comparison = explain_comparison(detail, other, peer) if other is not None else None
            return {**detail, "rank_comparison": comparison, "factor_breakdown": factor_breakdown(detail, other)}
        if published.has_evaluation(evaluation_id):
            raise HTTPException(404, "GN division not found in this evaluation.")

        job = request.app.state.jobs.get(evaluation_id)
        if job is None:
            raise HTTPException(404, "Evaluation not found.")
        if job["status"] != "completed":
            raise HTTPException(409, "This evaluation has no completed result.")
        raise HTTPException(404, "Snapshot details are unavailable for this evaluation.")

    return api


app = create_app()
