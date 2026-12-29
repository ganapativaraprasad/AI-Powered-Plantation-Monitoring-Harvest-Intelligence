"""Durable job records and a bounded, in-process analysis worker."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from io import BytesIO
from threading import Event
from time import perf_counter
from typing import Literal
from uuid import uuid4

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from gridfs.errors import NoFile
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from backend.tree_count.gemini import GeminiFailure
from backend.tree_count.telemetry import AnalysisStopped, TreeTelemetry

from .auth import role, user_required
from .database import now
from .engine import AnalysisError, LABELS, StoredEvaluation, evaluate, evaluate_harvest_time
from .local_tree import LocalTreeFailure
from .surveys import editable, get_survey, require_analysis_mode, revise, stored_image
from .ownership import capture_allowed, context, staff
from .tree_counting import GeminiTreeProvider

router = APIRouter(tags=["Analysis"])


class Run(BaseModel):
    survey_id: str
    image_ids: list[str] = Field(min_length=1, max_length=20)
    mode: Literal["single", "batch", "multiview"] = "batch"
    model: str | None = None
    verification_model: str | None = None
    fallback_model: str | None = None
    profile: Literal["Standard", "Accuracy-focused", "Deep Analysis"] = "Standard"
    customization: Literal["Standard Gemini", "Research-Enhanced Gemini", "Few-Shot Gemini"] = "Research-Enhanced Gemini"
    thinking: Literal["default", "minimal", "low", "medium", "high", "xhigh"] = "low"
    media: Literal["default", "low", "medium", "high"] = "high"
    crop_mode: Literal["Off", "Selected region", "Overlapping regions"] = "Off"
    roi: tuple[int, int, int, int] | None = None
    verify: bool = False
    isolate_roi: bool = False
    harvest_context: dict | None = None


class TreeRun(Run):
    provider: Literal["gemini", "local"] | None = None
    scan_mode: Literal["regional", "overview"] = "overview"
    palms_only: bool = False
    verify: bool = True
    retry_result_id: str | None = None

    def tree_options(self):
        return self.model_dump(include={"model", "scan_mode", "palms_only", "verify", "verification_model"})


class CombinedRun(BaseModel):
    tree: TreeRun
    fruit: Run


def unlock_survey(db, job):
    db.surveys.update_one({"_id": job["survey_id"], "running_job": job["_id"]},
                          {"$unset": {"running_job": ""}, "$inc": {"revision": 1}, "$set": {"updated_at": now()}})


def start_job(db, job, **fields):
    return bool(db.jobs.update_one({"_id": job["_id"], "active": True, "status": "queued"},
                                   {"$set": {"status": "running", "started_at": now(), **fields}}).modified_count)


def finish_job(db, job, status, **fields):
    try:
        unlock_survey(db, job)
    finally:
        query = {"_id": job["_id"], "active": True}
        values = {**fields, "active": False, "finished_at": now()}
        updated = db.jobs.update_one({**query, "cancel_requested": {"$ne": True}}, {"$set": {**values, "status": status}})
        if not updated.matched_count:
            if "tree_stage" in values:
                values["tree_stage"] = "cancelled"
            db.jobs.update_one({**query, "cancel_requested": True}, {"$set": {**values, "status": "cancelled"}})


def tree_provider(app, name=None):
    default = app.state.tree
    if default and default.name == "gemini" and name == "local":
        return app.state.local_tree
    if default and name in (None, default.name):
        return default
    return None


def run_tree_job(app, job, specs, data, actor_id, combined=False):
    db = app.state.db
    job_id, survey_id = job["_id"], job["survey_id"]
    started = now()
    if not combined and not start_job(db, job):
        return
    stop = app.state.analysis_stops[job_id]

    def stage(label):
        if stop.is_set():
            raise AnalysisStopped
        fraction = {
            "image preprocessing": .10, "local palm detection": .20, "image analysis": .20,
            "crown detection": .20, "species classification": .50,
            "ambiguous species verification": .80, "preparing results": .95, "waiting for Gemini rate limit": .10,
        }[label]
        if telemetry.region and label in {"crown detection", "species classification", "ambiguous species verification"}:
            index, total, recovery = telemetry.region
            fraction = (.75 if recovery else .15) + (.19 if recovery else .60) * (index + fraction) / total
        db.jobs.update_one({"_id": job_id}, {
            "$set": {"tree_stage": label, "tree_retry": None},
            "$max": {"tree_fraction": fraction},
        })

    def retry(delay, attempt, attempts):
        if stop.is_set():
            raise AnalysisStopped
        db.jobs.update_one({"_id": job_id}, {"$set": {
            "tree_retry": {"delay": delay, "attempt": attempt, "attempts": attempts},
        }})

    failed = 0
    batch_error = None
    partial = 0
    status = "interrupted"
    worker_started = perf_counter()
    try:
        actor = db.users.find_one({"_id": actor_id, "active": True, "role": {"$in": ["supervisor", "farmer"]}})
        if actor is None:
            raise PermissionError("Tree job actor no longer has access.")
        survey = get_survey(db, survey_id, actor)
        capture_allowed(survey, actor)
        if survey.get("running_job") != job_id:
            raise PermissionError("Tree job no longer owns the survey.")
        provider = tree_provider(app, job.get("tree_provider"))
        if provider is None:
            raise RuntimeError("Tree counting provider is unavailable.")
        options = data.tree_options() if isinstance(provider, GeminiTreeProvider) else {}
        with provider.batch(**options) as batch:
            for (original,) in specs:
                if stop.is_set():
                    break
                image = stored_image(survey, original["_id"])
                if image["view"] != "top" or image["grid_id"] != original["grid_id"]:
                    raise ValueError("Tree job image changed after submission.")
                telemetry = TreeTelemetry(stage, retry, stop=stop)
                result = {"_id": f"{job_id}-{image['_id']}", "survey_id": survey_id, "job_id": job_id, **context(job),
                          "kind": "tree", "tree_provider": provider.name, "image_ids": [image["_id"]],
                          "created_at": now(), "analysis_config": options}
                has_annotation = False
                error = None
                try:
                    if batch_error:
                        raise type(batch_error)(f"Skipped after a provider failure. {batch_error}")
                    with telemetry.time("gridfs_read"):
                        with app.state.bucket.open_download_stream(ObjectId(image["grid_id"])) as file:
                            content = file.read()
                    tree = batch.analyze(survey_id, image, content, actor_id=actor_id, telemetry=telemetry)
                    telemetry.check_stop()
                    if tree.survey_id != survey_id or tree.image_id != image["_id"]:
                        raise ValueError("Tree provider returned a mismatched survey or image ID.")
                    if tree.annotation_jpeg is not None:
                        with telemetry.time("gridfs_annotation_write"):
                            app.state.bucket.upload_from_stream_with_id(
                                result["_id"], image["name"] + ".annotated.jpg", tree.annotation_jpeg,
                                metadata={**context(job), "survey_id": survey_id, "image_id": tree.image_id},
                            )
                        has_annotation = True
                        tree.annotated_image_url = f"/api/v1/tree-count/results/{result['_id']}/annotation"
                    result["record"] = tree.model_dump()
                    if tree.analysis_status == "partial":
                        # Preserve the saved count and stop further requests after a provider failure.
                        error = result["record"]["overview_review"]["error"]
                        batch_error = GeminiFailure(error, stop_batch=True)
                    result["source"] = "mock" if tree.is_mock else "provider"
                except AnalysisStopped:
                    break
                except (GeminiFailure, LocalTreeFailure) as failure:
                    error = str(failure)
                    if failure.stop_batch:
                        batch_error = failure
                except Exception:
                    error = "This image could not be processed. Check the inputs and retry."
                if stop.is_set():
                    if has_annotation:
                        app.state.bucket.delete(result["_id"])
                    break
                provisional = bool(result.get("record", {}).get("overview_review"))
                if error and has_annotation and not provisional:
                    app.state.bucket.delete(result["_id"])
                    has_annotation = False
                result.update(analysis_status="partial" if provisional else "failed" if error else "completed", error=error)
                result["performance"] = telemetry.snapshot()
                try:
                    with telemetry.time("mongodb_result_insert"):
                        db.results.insert_one(result)
                except Exception:
                    if has_annotation and not db.results.find_one({"_id": result["_id"]}):
                        app.state.bucket.delete(result["_id"])
                    raise
                if not error:
                    batch.committed()
                db.results.update_one({"_id": result["_id"]}, {"$set": {"performance": telemetry.snapshot()}})
                partial += int(provisional)
                failed += int(bool(error) and not provisional)
                db.jobs.update_one({"_id": job_id}, {
                    "$inc": {"done": 1, "failed": int(bool(error) and not provisional)},
                    "$set": {"tree_stage": result["analysis_status"], "tree_fraction": 0, "tree_retry": None},
                })
        status = "cancelled" if stop.is_set() else "partial" if partial or 0 < failed < len(specs) else "failed" if failed else "completed"
    finally:
        if not combined:
            finish_job(db, job, status, tree_stage=status, tree_retry=None, performance={
                "total_seconds": round((now() - job["created_at"]).total_seconds(), 6),
                "queue_seconds": round((started - job["created_at"]).total_seconds(), 6),
                "worker_seconds": round(perf_counter() - worker_started, 6),
            })
    return status


def run_job(app, job, specs, data, actor_id, combined=False):
    if job["kind"] == "tree":
        return run_tree_job(app, job, specs, data, actor_id, combined)
    db = app.state.db
    progress_fields = {"fruit_started_at": now(), "fruit_stage": "Preparing fruit images"}
    if combined:
        db.jobs.update_one({"_id": job["_id"]}, {"$set": progress_fields})
    elif not start_job(db, job, **progress_fields):
        return
    stop = app.state.analysis_stops[job["_id"]]
    failed = 0
    blocked = None
    try:
        actor = db.users.find_one({"_id": actor_id, "active": True})
        if not actor:
            raise PermissionError("Analysis actor no longer has access.")
        survey = get_survey(db, job["survey_id"], actor)
        capture_allowed(survey, actor)
        if survey.get("running_job") != job["_id"]:
            raise PermissionError("Analysis job no longer owns the survey.")
        def analyze_group(group, blocked):
            if stop.is_set():
                return 0, None
            image_ids = [item["_id"] for item in group]
            result = {"_id": uuid4().hex, "survey_id": job["survey_id"], "job_id": job["_id"], **context(job),
                      "kind": job["kind"], "image_ids": image_ids, "created_at": now()}
            try:
                if blocked:
                    raise AnalysisError(blocked[1], blocked[0])
                content = []
                for item in group:
                    with app.state.bucket.open_download_stream(ObjectId(item["grid_id"])) as file:
                        content.append(file.read())
                images = [app.state.engine.validate(body, item["name"]) for item, body in zip(group, content)]
                captured = group[0].get("captured_on")
                def progress(stage, model=None):
                    if stop.is_set():
                        raise AnalysisStopped
                    update = {"fruit_stage": stage}
                    if model:
                        update["fruit_model"] = model
                    db.jobs.update_one({"_id": job["_id"], "active": True}, {"$set": update})

                result["record"] = app.state.engine.analyze(images, data, date.fromisoformat(captured) if captured else None,
                                                           progress=progress, stop=stop)
                result["source"] = "gemini"
                error = result["record"].get("error")
                error_kind = result["record"].get("error_kind")
                if error and error_kind in {"auth", "quota", "local_limit", "model"}:
                    blocked = (error_kind, error)
            except AnalysisError as exc:
                error = f"Skipped after a Gemini project or model failure. {exc}" if blocked else str(exc)
                if exc.kind in {"auth", "quota", "local_limit", "model"}:
                    blocked = blocked or (exc.kind, str(exc))
            except Exception:
                error = "This image could not be processed. Check the inputs and retry."
            if stop.is_set():
                return 0, None
            result.update(analysis_status="failed" if error else "completed", error=error)
            db.results.insert_one(result)
            db.jobs.update_one({"_id": job["_id"]}, {"$inc": {"done": 1, "failed": int(bool(error))}})
            return int(bool(error)), blocked

        # Limit simultaneous independent Gemini targets. A project-level error
        # stops subsequent waves, while results already in flight can finish.
        width = 1 if combined or data.profile == "Deep Analysis" else 2
        with ThreadPoolExecutor(max_workers=width) as pool:
            for start in range(0, len(specs), width):
                if stop.is_set():
                    break
                tasks = [pool.submit(analyze_group, group, blocked) for group in specs[start:start + width]]
                for future in as_completed(tasks):
                    count, failure = future.result()
                    failed += count
                    blocked = blocked or failure
        status = "cancelled" if stop.is_set() else "partial" if 0 < failed < len(specs) else "failed" if failed else "completed"
    except Exception:
        status = "interrupted"
    finally:
        if not combined:
            finish_job(db, job, status)
    return status


def run_combined_job(app, job, tree_specs, fruit_specs, tree_config, fruit_config, actor_id):
    db = app.state.db
    if not start_job(db, job, phase="both"):
        return
    status = "interrupted"
    try:
        def module(kind, specs, config):
            try:
                outcome = run_job(app, {**job, "kind": kind}, specs, config, actor_id, combined=True)
            except Exception:
                outcome = "interrupted"
            db.jobs.update_one({"_id": job["_id"]}, {"$set": {f"{kind}_status": outcome}})
            return outcome

        with ThreadPoolExecutor(max_workers=2) as pool:
            tree = pool.submit(module, "tree", tree_specs, tree_config)
            fruit = pool.submit(module, "fruit", fruit_specs, fruit_config)
            tree_status, fruit_status = tree.result(), fruit.result()
        if "cancelled" in (tree_status, fruit_status):
            status = "cancelled"
        elif tree_status == fruit_status and tree_status != "partial":
            status = tree_status
        elif {tree_status, fruit_status} & {"completed", "partial"}:
            status = "partial"
        elif "failed" in (tree_status, fruit_status):
            status = "failed"
    finally:
        finish_job(db, job, status)


def plan_run(app, survey, data, kind):
    db = app.state.db
    require_analysis_mode(survey, kind)
    images = [stored_image(survey, key) for key in dict.fromkeys(data.image_ids)]
    if not images or any(item["view"] != ("top" if kind == "tree" else "close") for item in images):
        raise HTTPException(422, "Choose images from the matching category.")
    if kind == "tree" and data.retry_result_id:
        if len(images) != 1:
            raise HTTPException(422, "A tree-count retry requires exactly one image.")
        latest = db.results.find_one({"survey_id": data.survey_id, "kind": "tree", "image_ids": images[0]["_id"]},
                                     sort=[("created_at", -1)])
        if latest is None or latest["_id"] != data.retry_result_id or latest["analysis_status"] not in {"failed", "partial"}:
            raise HTTPException(409, "This image no longer has that incomplete tree-count attempt to retry.")
        previous_provider = latest.get("tree_provider")
        if data.provider is None and previous_provider in {"gemini", "local"}:
            data = data.model_copy(update={"provider": previous_provider})
        # Reuse the failed Gemini request's settings when retrying the same provider.
        # An explicitly selected different provider starts its own analysis.
        if latest.get("analysis_config") and previous_provider in (None, data.provider):
            data = data.model_copy(update=latest["analysis_config"])
    if kind == "tree":
        provider = tree_provider(app, data.provider)
        if not provider:
            raise HTTPException(503, "The requested tree counting provider is disabled." if data.provider else "Tree counting is disabled.")
        if provider.configuration_error:
            raise HTTPException(503, provider.configuration_error)
        if not data.verify:
            data = data.model_copy(update={"verification_model": None})
        if isinstance(provider, GeminiTreeProvider):
            try:
                data = provider.resolve_config(data)
            except AnalysisError as error:
                raise HTTPException(422 if error.kind == "model" else 503, str(error)) from None
    if data.mode == "single" and len(images) != 1 or data.mode == "multiview" and len(images) < 2:
        raise HTTPException(422, "Choose the correct number of images for this analysis mode.")
    if data.mode == "multiview" and len({item.get("captured_on") for item in images}) > 1:
        raise HTTPException(422, "Same-bunch views must share a capture date.")
    if data.isolate_roi and (data.crop_mode != "Selected region" or data.mode == "multiview"):
        raise HTTPException(422, "A manual bunch region requires selected-region cropping and independent analysis.")
    if data.crop_mode == "Selected region" and (not data.roi or not
            (0 <= data.roi[0] < data.roi[2] <= 100 and 0 <= data.roi[1] < data.roi[3] <= 100)):
        raise HTTPException(422, "Enter an increasing crop rectangle between 0 and 100.")
    if kind == "fruit":
        try:
            data = app.state.engine.resolve_config(data)
        except AnalysisError as error:
            raise HTTPException(422 if error.kind == "model" else 503, str(error)) from None
    specs = [images] if data.mode == "multiview" and kind == "fruit" else [[item] for item in images]
    return specs, data


def execute_job(worker, app, job, args, actor_id):
    try:
        worker(app, job, *args, actor_id)
    finally:
        app.state.analysis_stops.pop(job["_id"], None)


def queue_job(app, survey, kind, groups, worker, args, actor_id, *, tree_provider_name=None):
    db = app.state.db
    job = {"_id": uuid4().hex, "survey_id": survey["_id"], "kind": kind, **context(survey),
           "image_ids": [image["_id"] for group in groups for image in group], "status": "queued",
           "active": True, "requested_by": actor_id, "total": len(groups), "done": 0, "failed": 0, "created_at": now()}
    if tree_provider_name:
        job["tree_provider"] = tree_provider_name
    revise(db, survey, lambda row: row.update(running_job=job["_id"]))
    app.state.analysis_stops[job["_id"]] = Event()
    try:
        db.jobs.insert_one(job)
        app.state.executor.submit(execute_job, worker, app, job, args, actor_id)
    except (DuplicateKeyError, RuntimeError):
        app.state.analysis_stops.pop(job["_id"], None)
        db.jobs.update_one({"_id": job["_id"]}, {"$set": {"active": False, "status": "interrupted"}})
        db.surveys.update_one({"_id": survey["_id"], "running_job": job["_id"]},
                              {"$unset": {"running_job": ""}, "$inc": {"revision": 1}})
        raise HTTPException(409, "This survey already has an analysis or the worker is unavailable.") from None
    return job


def submit(request, data, user, kind):
    staff(user, "supervisor", "farmer")
    app = request.app
    survey = get_survey(app.state.db, data.survey_id, user)
    capture_allowed(survey, user)
    editable(survey)
    specs, data = plan_run(app, survey, data, kind)
    return queue_job(app, survey, kind, specs, run_job, (specs, data), user["_id"],
                     tree_provider_name=(data.provider or app.state.tree.name) if kind == "tree" else None)


@router.post("/analysis/both", status_code=202)
def analyze_both(data: CombinedRun, request: Request, user=Depends(user_required)):
    staff(user, "supervisor", "farmer")
    if data.tree.survey_id != data.fruit.survey_id:
        raise HTTPException(422, "Choose images from the same survey.")
    app = request.app
    survey = get_survey(app.state.db, data.tree.survey_id, user)
    capture_allowed(survey, user)
    editable(survey)
    tree, tree_config = plan_run(app, survey, data.tree.model_copy(update={"mode": "batch"}), "tree")
    fruit, fruit_config = plan_run(app, survey, data.fruit, "fruit")
    return queue_job(app, survey, "both", tree+fruit, run_combined_job, (tree, fruit, tree_config, fruit_config), user["_id"],
                     tree_provider_name=tree_config.provider or app.state.tree.name)


@router.get("/fruit/models")
def models(request: Request, check: bool = False, user=Depends(user_required)):
    if check:
        staff(user)
    try:
        return request.app.state.engine.models(check)
    except AnalysisError as error:
        raise HTTPException(503, str(error)) from None
    except Exception:
        raise HTTPException(502, "Gemini model access could not be checked.") from None


@router.post("/fruit/analyze", status_code=202)
def single(data: Run, request: Request, user=Depends(user_required)):
    return submit(request, data.model_copy(update={"mode": "single"}), user, "fruit")


@router.post("/fruit/analyze-batch", status_code=202)
def batch(data: Run, request: Request, user=Depends(user_required)):
    return submit(request, data.model_copy(update={"mode": "batch"}), user, "fruit")


@router.post("/fruit/analyze-multiview", status_code=202)
def multiview(data: Run, request: Request, user=Depends(user_required)):
    return submit(request, data.model_copy(update={"mode": "multiview"}), user, "fruit")


@router.post("/tree-count/analyze", status_code=202)
def tree(data: TreeRun, request: Request, user=Depends(user_required)):
    return submit(request, data.model_copy(update={"mode": "batch"}), user, "tree")


@router.get("/tree-count/models")
def tree_models(request: Request, check: bool = False, user=Depends(user_required)):
    if check:
        staff(user)
    provider = request.app.state.tree
    if not isinstance(provider, GeminiTreeProvider):
        return {"default": None, "models": []}
    if check and provider.configuration_error:
        raise HTTPException(503, provider.configuration_error)
    try:
        return provider.models(check)
    except AnalysisError as error:
        raise HTTPException(503, str(error)) from None
    except Exception:
        raise HTTPException(502, "Gemini model access could not be checked.") from None


@router.get("/tree-count/status")
def tree_status(request: Request, user=Depends(user_required)):
    provider = request.app.state.tree
    status = {"provider": provider.name if provider else "disabled", "is_mock": bool(provider and provider.name == "mock")}
    if provider and provider.configuration_error:
        status["error"] = provider.configuration_error
    return status


@router.get("/tree-count/providers")
def tree_providers(request: Request, user=Depends(user_required)):
    default = tree_provider(request.app)
    local = tree_provider(request.app, "local")
    return {
        "default": default.name if default else None,
        "providers": [
            {"name": provider.name, "error": provider.configuration_error}
            for provider in (default, local) if provider
        ],
    }


@router.get("/jobs/{ident}")
def job_status(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    job = db.jobs.find_one({"_id": ident})
    if not job:
        raise HTTPException(404, "Job not found.")
    get_survey(db, job["survey_id"], user)
    return job


@router.post("/jobs/{ident}/cancel", status_code=204)
def cancel_job(ident: str, request: Request, user=Depends(user_required)):
    staff(user, "supervisor", "farmer")
    app = request.app
    db = app.state.db
    job = job_status(ident, request, user)
    capture_allowed(get_survey(db, job["survey_id"], user), user)
    if job.get("requested_by") not in (None, user["_id"]):
        raise HTTPException(403, "Only the person who started the analysis can cancel it.")
    active = {"_id": ident, "active": True}
    queued = db.jobs.find_one_and_update({**active, "status": "queued"}, {
        "$set": {"active": False, "status": "cancelled", "cancel_requested": True, "finished_at": now()},
    }, return_document=ReturnDocument.AFTER)
    if queued:
        unlock_survey(db, queued)
        return
    running = db.jobs.find_one_and_update({**active, "status": "running"}, {
        "$set": {"cancel_requested": True},
    }, return_document=ReturnDocument.AFTER)
    if running:
        if (stop := app.state.analysis_stops.get(ident)) is not None:
            stop.set()


def result_for(request, ident, kind, user):
    db = request.app.state.db
    row = db.results.find_one({"_id": ident, "kind": kind})
    if not row:
        raise HTTPException(404, "Result not found.")
    get_survey(db, row["survey_id"], user)
    return row


@router.get("/fruit/results/{ident}")
def fruit_result(ident: str, request: Request, user=Depends(user_required)):
    return result_for(request, ident, "fruit", user)


@router.get("/tree-count/results/{ident}")
def tree_result(ident: str, request: Request, user=Depends(user_required)):
    return result_for(request, ident, "tree", user)


def redraw_gemini_annotation(request, row, user):
    from backend.tree_count.pipeline import ANNOTATION_STYLE_VERSION, InvalidImage, annotate, open_image
    from backend.tree_count.schema import TreeDetectionWithCrownCenter

    record = row.get("record", {})
    if (row.get("tree_provider") != "gemini" or not record.get("annotated_image_url")
            or record.get("annotation_style_version") == ANNOTATION_STYLE_VERSION
            or "trees" not in record or len(row["image_ids"]) != 1):
        return None

    survey = get_survey(request.app.state.db, row["survey_id"], user)
    try:
        image = stored_image(survey, row["image_ids"][0])
        with request.app.state.bucket.open_download_stream(ObjectId(image["grid_id"])) as file:
            original = open_image(BytesIO(file.read()))
        trees = [
            TreeDetectionWithCrownCenter.model_validate({
                **{key: value for key, value in tree.items() if key not in {"id", "box_px"}},
                "crown_center_2d": tree.get("crown_center_2d"),
            })
            for tree in record["trees"]
        ]
        _, jpeg = annotate(original, trees)
        return jpeg.tobytes()
    except (HTTPException, NoFile, InvalidImage, ValueError):
        # Older records can be missing the original upload or detection metadata.
        return None


@router.get("/tree-count/results/{ident}/annotation", response_class=Response, responses={
    200: {"content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}},
})
def tree_annotation(ident: str, request: Request, user=Depends(user_required)):
    row = result_for(request, ident, "tree", user)
    jpeg = redraw_gemini_annotation(request, row, user)
    if jpeg is None:
        try:
            with request.app.state.bucket.open_download_stream(ident) as file:
                jpeg = file.read()
        except NoFile:
            raise HTTPException(404, "Annotation not found.") from None
    return Response(jpeg, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


def list_results(request, survey, user, kind, offset, limit):
    db = request.app.state.db
    get_survey(db, survey, user)
    query = {"survey_id": survey, "kind": kind}
    return {"items": list(db.results.find(query).sort("created_at", -1).skip(offset).limit(limit)),
            "total": db.results.count_documents(query)}


@router.get("/fruit/results")
def fruit_results(request: Request, survey_id: str, offset: int = 0, limit: int = 30, user=Depends(user_required)):
    return list_results(request, survey_id, user, "fruit", max(0, offset), max(1, min(limit, 100)))


@router.get("/tree-count/results")
def tree_results(request: Request, survey_id: str, offset: int = 0, limit: int = 30, user=Depends(user_required)):
    return list_results(request, survey_id, user, "tree", max(0, offset), max(1, min(limit, 100)))


class Label(BaseModel):
    field: str
    label: str
    source: str = Field(min_length=3, max_length=500)
    independently_verified: Literal[True]


@router.put("/fruit/evaluation/{ident}")
def verify(ident: str, data: Label, request: Request, user=Depends(user_required)):
    role(user, "manager")
    row = result_for(request, ident, "fruit", user)
    if row["source"] != "gemini":
        raise HTTPException(422, "Only actual Gemini attempts are eligible for evaluation.")
    if data.field != "verified_readiness_date" and data.label not in LABELS.get(data.field, ()):
        raise HTTPException(422, "Choose a valid independent ground-truth label.")
    if data.field == "verified_readiness_date":
        try:
            if date.fromisoformat(data.label) > date.today():
                raise ValueError()
        except ValueError:
            raise HTTPException(422, "Provide an observed readiness date in YYYY-MM-DD format.") from None
    request.app.state.db.labels.replace_one({"_id": ident + ":" + data.field},
        {"_id": ident + ":" + data.field, "result_id": ident, "survey_id": row["survey_id"], **context(row),
         "field": data.field, "value": data.label, "source": data.source, "verified_by": user["_id"], "at": now()},
        upsert=True)
    return {"saved": True}


@router.get("/fruit/evaluation/metrics")
def metrics(request: Request, field: str = "research_classification", user=Depends(user_required)):
    from .surveys import scope
    staff(user)
    if field not in LABELS:
        raise HTTPException(422, "Unknown evaluation task.")
    db = request.app.state.db
    surveys = [x["_id"] for x in db.surveys.find(scope(user, db), {"_id": 1})]
    labels = {}
    dates = {}
    for row in db.labels.find({"survey_id": {"$in": surveys}}):
        if row["field"] == "verified_readiness_date":
            dates[row["result_id"]] = date.fromisoformat(row["value"])
        else:
            labels.setdefault(row["result_id"], {})[row["field"]] = row["value"]
    grouped = {}
    for row in db.results.find({"_id": {"$in": list(set(labels) | set(dates))}, "kind": "fruit", "record.options": {"$exists": True}}):
        item = StoredEvaluation(row)
        key = (item.options.model, item.record.get("prompt_version"), item.options.profile)
        grouped.setdefault(key, []).append(item)
    return {"tasks": LABELS, "groups": [{"model": model, "prompt": prompt, "profile": profile,
              "metrics": evaluate(items, labels, field),
              "timing": evaluate_harvest_time([item for item in items if item.fruit_intelligence.harvest_time], dates)}
              for (model, prompt, profile), items in grouped.items()]}


class TreeVerification(BaseModel):
    count: int = Field(ge=0)
    notes: str = Field(min_length=3, max_length=3000)


@router.put("/tree-count/results/{ident}/verification")
def verify_tree(ident: str, data: TreeVerification, request: Request, user=Depends(user_required)):
    role(user, "supervisor")
    row = result_for(request, ident, "tree", user)
    if not row.get("farm_id") or row.get("source") != "provider" or row["analysis_status"] != "completed" or row.get("record", {}).get("is_mock"):
        raise HTTPException(422, "Only completed real tree analysis can be verified.")
    if len(data.notes.strip()) < 3:
        raise HTTPException(422, "Describe the field verification.")
    entry = {"count": data.count, "notes": data.notes.strip(), "by": user["_id"], "at": now()}
    request.app.state.db.results.update_one({"_id": ident}, {"$set": {"verification": entry},
                                                           "$push": {"verification_history": entry}})
    return {"saved": True}
