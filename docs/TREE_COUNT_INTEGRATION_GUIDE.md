# Teammate tree-count integration

Implement the `TreeProvider` protocol in `backend/app/tree_counting.py` and register it in `provider_for()`. The existing `mock` provider returns a deterministic demonstration count; `disabled` turns counting off. Configure the selected provider through `TREE_COUNT_PROVIDER`.

1. Upload JPEG, PNG or WebP to `POST /api/v1/surveys/{survey_id}/images` as multipart `image` with `view=top` and optional `captured_on`.
2. Call `POST /api/v1/tree-count/analyze` with the survey ID and stored image IDs. The worker resolves the authorized GridFS image.
3. Implement `analyze(survey_id, image_metadata, content)`. Return matching `survey_id` and `image_id`, a nonnegative `total_tree_count`, optional `tree_counts_by_type`, `annotated_image_url`, `model_version`, and `is_mock`. Set `is_mock=false` for actual inference. For annotations use an authorized endpoint or approved HTTPS resource.
4. Poll `GET /api/v1/jobs/{job_id}`. Read `GET /api/v1/tree-count/results?survey_id=…`, `GET /api/v1/tree-count/results/{id}` and `GET /api/v1/tree-count/status`. The frontend displays mock provenance and annotations when available.
5. Raise an exception for an unanalyzable image or provider failure. The worker records that attempt as failed and preserves other successes. Use explicit timeouts for remote providers.

Use the MongoDB integration suite and add provider contract fixtures for known counts and failed images. Provider integration does not require changes to the fruit engine, role checks, or harvest workflow.
