# Tree-count integration

The survey worker calls a `TreeProvider` from `backend/app/tree_counting.py`. The `gemini` provider calls `TreeCounter.predict()` in `backend/tree_count/`, which loads its own prompts and knowledge files. Gemini 3.5 Flash-Lite runs V6 crown detection, species classification, and selective species verification. Large images are inspected in overlapping regions so dense and distant crowns receive a dedicated scan. Uncovered textured foliage receives a bounded follow-up scan for missed crowns. Crown centres assign detections to one region, and repeats across crop scales are merged before drawing the numbered JPEG in original-image coordinates. Regional scans use additional Gemini requests and can take longer. In **Gemini settings**, supervisors can select a model using the tree provider's own access catalog, choose the accuracy-focused regional scan or faster whole-image scan, restrict the scope to palms, and configure selective species verification. Combined surveys keep tree and fruit settings independent. Failed scans retain their original settings and completed regions in the existing retry cache; a partial regional count is not saved as a completed result.

Set `TREE_COUNT_PROVIDER=gemini` in `backend/.env`, then restart the API. Tree counting uses the same `GEMINI_API_KEY` as fruit analysis, from the process environment or `backend/.env`. Set `TREE_COUNT_GEMINI_API_KEY` in `backend/.env` or the process environment only when tree counting uses a separate Google project. When both use the same Google project, its quotas apply to both features. Use `mock` for deterministic demo counts or `disabled` to turn tree counting off. AI Results opens separate **Tree count** and **Fruit & harvest** views. Opening results from a completed job takes you to the corresponding view. Each count is for the selected overhead image, so overlapping views are kept separate. Saved demo counts stay under **Previous attempts and demo results**. On an editable survey, **Run Gemini on demo images** scans the original stored images using the live provider.

1. Upload JPEG, PNG or WebP to `POST /api/v1/surveys/{survey_id}/images` as multipart `image` with `view=top` and optional `captured_on`.
2. Call `POST /api/v1/tree-count/analyze` with the survey ID and stored image IDs. The worker resolves the authorized GridFS image.
3. Poll `GET /api/v1/jobs/{job_id}`. Read `GET /api/v1/tree-count/results?survey_id=…`, `GET /api/v1/tree-count/results/{id}`, and `GET /api/v1/tree-count/status`.
4. A completed Gemini record keeps the existing result fields and adds the prompt version, partial and doubtful detection counts, removed duplicate count, and numbered `trees`. Each tree has a species, visibility flags, a normalized box `[ymin,xmin,ymax,xmax]`, a pixel box `[left,top,right,bottom]`, and a normalized crown centre `[y,x]` where supported. Species counts sum to `total_tree_count`. Partial trees can contribute to that total, while doubtful detections are counted separately.
5. Open the original through the existing survey image endpoint. Follow `annotated_image_url` for the GridFS JPEG at `GET /api/v1/tree-count/results/{id}/annotation`. Both endpoints require a bearer token and survey access.

V5 can make up to three requests per image before retries. Requests have a 90-second timeout and up to three attempts for transient failures. One Gemini client serves each batch and closes when the batch ends. Each image has its own prediction state.

For temporary Gemini rate limits, the worker waits for the provider's retry delay and repeats the interrupted request. Automatic rate-limit waits are capped at 90 seconds per request. If quota remains unavailable, the scan stops and keeps completed work in the retry cache.

The tree provider paces requests across batches in the current backend process. Gemini 3.5 Flash-Lite runs at up to 12 tree requests per rolling minute, leaving headroom under the 15-request limit shown for this project's tier. An optional `TREE_COUNT_GEMINI_VERIFICATION_MODEL` can verify an ambiguous set of crowns once per image. Automatic verification uses the primary model when the preferred model is busy or unavailable. In **Gemini settings**, choose **Use primary model** to use the counting model for every verification call. Per-request performance records show the model called at each stage.

Use **Retry failed image** to retry a failed image. The worker can resume its pending V5 stage from validated data held in memory for 15 minutes from the initial attempt. It requires the same authorized supervisor, survey, GridFS image and byte digest, and provider configuration. The cache is capped at 32 entries. A cache miss, expiry, or backend restart starts a fresh scan. A finished result clears its checkpoint. Earlier failed attempts remain in the survey history. A provider-wide failure, such as exhausted quota, skips remaining images in that job.

Tree jobs report the current measured stage and processing status through the job endpoint. Each result's `performance` includes per-attempt request durations and available HTTP codes and token counts, along with preprocessing, annotation, GridFS, and MongoDB result-insert timings. A skipped or resumed stage has no newly measured prediction time. Job totals include time in the queue. The performance metadata omits the key, prompts, and image data.

Run the offline engine and MongoDB workflow suites from the repository root:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s backend/tree_count/tests -v
$env:RUN_MONGO_TESTS='1'
.\.venv\Scripts\python.exe -B -m unittest discover -s backend/tests -v
```
