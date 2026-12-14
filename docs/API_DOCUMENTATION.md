# REST API

Base path is `/api/v1`. [Live OpenAPI](http://127.0.0.1:8000/docs) provides the exact schemas. Use a bearer access token and allow cookies on authentication calls. Invalid requests return 400/422, expired sessions 401, wrong roles 403, unavailable scoped resources 404, conflicting transitions 409 and database interruptions 503.

| Endpoint | Contract |
| --- | --- |
| POST /auth/login, /auth/refresh, /auth/logout | Start, rotate or revoke sessions |
| GET /auth/me, /areas | Profile and scoped land assignments |
| GET, POST /surveys | Filter and page surveys, or create within an assigned section |
| GET /surveys/{id} | Survey, results, current job and candidate IDs |
| POST /surveys/{id}/images | Multipart image, view (top or close), optional captured_on ISO date |
| GET, DELETE /surveys/{id}/images/{image_id} | Authorized original download and pre-analysis removal |
| GET /fruit/models | Configured Gemini models with optional account check |
| POST /fruit/analyze, /fruit/analyze-batch, /fruit/analyze-multiview | Queue explicit stored close-view image IDs |
| POST /tree-count/analyze | Queue top-view image IDs |
| GET /jobs/{id} | Job state, total, done and failed |
| GET /fruit/results, /tree-count/results | Page survey-scoped results by survey_id. Add /{id} for one result |
| GET /tree-count/status | Provider name and simulation flag |
| POST /surveys/{id}/decision | Validated review, submit, note, recheck, reject, approve or progress |
| PUT /fruit/evaluation/{id} | Independently verified manager label and source |
| GET /fruit/evaluation/metrics | Accuracy, coverage, class metrics and observed timing pairs |
| GET /notifications, PATCH /notifications/{id} | List and acknowledge notices |
