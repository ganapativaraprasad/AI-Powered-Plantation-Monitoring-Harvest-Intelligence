# REST API

Base path is `/api/v1`. [Live OpenAPI](http://127.0.0.1:8000/docs) provides the exact schemas. Use a bearer access token and allow cookies on authentication calls. Invalid requests return 400/422, expired sessions 401, wrong roles 403, unavailable scoped resources 404, conflicting transitions 409 and database interruptions 503.

| Endpoint | Contract |
| --- | --- |
| POST /auth/login, /auth/refresh, /auth/logout | Start, rotate or revoke sessions |
| GET /auth/me, /areas | Profile and scoped land assignments |
| PATCH /auth/me/profile | Edit your staff contact details and language using the last profile version |
| GET /survey-lands | Paged geographic records for farms assigned to the signed-in supervisor or manager |
| PUT /farms/{id}/boundary?version=N | Assigned supervisor imports a GeoJSON Polygon using the last read boundary version (zero for a first import) |
| GET, POST /surveys | Filter and page surveys, or create a survey on a registered farm |
| GET /surveys/{id} | Survey, results, current job and candidate IDs |
| PATCH /surveys/{id} | Edit draft or recheck survey details using the last survey revision |
| POST /surveys/{id}/images | Multipart image, view (top or close), optional captured_on ISO date. The survey must belong to an active farmer and farm |
| GET, DELETE /surveys/{id}/images/{image_id} | Authorized original download and pre-analysis removal |
| PATCH /surveys/{id}/images/{image_id} | Correct image type and capture date before analysis |
| GET /fruit/models | Configured Gemini models with optional account check |
| POST /fruit/analyze, /fruit/analyze-batch, /fruit/analyze-multiview | Queue explicit stored close-view image IDs |
| POST /tree-count/analyze | Queue top-view image IDs |
| GET /jobs/{id} | Job state, total, done and failed |
| GET /fruit/results, /tree-count/results | Page survey-scoped results by survey_id. Add /{id} for one result |
| GET /tree-count/status | Provider name and simulation flag |
| POST /surveys/{id}/decision | Validated review, submit, note, recheck, reject, approve or progress |
| PATCH /surveys/{id}/harvest-plan | Responsible manager reschedules a pending approved harvest with a reason |
| PUT /fruit/evaluation/{id} | Independently verified manager label and source |
| GET /fruit/evaluation/metrics | Accuracy, coverage, class metrics and observed timing pairs |
| GET /notifications, PATCH /notifications/{id} | List and acknowledge notices |

## Farmer and farm APIs

All routes use `/api/v1` and the existing role and session rules.

| Endpoint | Contract |
| --- | --- |
| GET, POST /farmers | Organization directory and summary, or Supervisor registration |
| GET /farmers/me, /farmers/{id} | Farmer 360° and summary, including latest verified count and recent analysis |
| PATCH /farmers/{id} | Farmer or registering supervisor updates contact and address details |
| PATCH /farms/{id}, /farms/{id}/sections/{section_id} | Assigned supervisor edits farm or section metadata using the last farm metadata version |
| GET, POST /farmers/{id}/photo | Scoped profile photograph, or first upload by the registering Supervisor |
| POST /auth/farmer-invitations/{id} | Registering Supervisor generates an expiring single-use activation token |
| POST /auth/activate-farmer | Farmer exchanges the token for account activation with their chosen password |
| GET, POST /farmers/{id}/farms | Paginated farm list or Supervisor farm registration with optional sections |
| GET /farms/{id} | Farm header, registration details and latest survey, count and harvest |
| GET /farms/{id}/{sections,surveys,images,results,jobs} | Farm-scoped records and analysis history |
| GET /value-help/{kind} | Filtered, paginated lookup and partial suggestions for farmers, farms, sections, surveys, harvests, locations and staff |
| GET /farmers/{id}/harvests | Filterable harvest history with independent cycle metrics. Pass `farm_id` for farm history |
| GET /farms/{id}/harvests/{id} | Scoped harvest detail |
| POST /farms/{id}/harvests | Manager records a historical harvest with a source reference |
| PUT /farms/{id}/harvests/{id} | Manager updates a historical entry. The change is audited |
| GET, POST /surveys | Staff can filter by `farmer_id` and `farm_id`. Supervisors must submit both `farmer_id` and a `farm_id` owned by that farmer. Farmers can select their own farm. An optional `section_id` must belong to the selected farm |
| POST /surveys/{id}/decision | Adds Farmer `submit_evidence` and Supervisor `return_evidence`. A new farm harvest completed by the Manager requires an actual date and quantity |
| PUT /tree-count/results/{id}/verification | Supervisor records a verified count and field note without changing model output |

Registry tables accept `offset`, `limit`, `sort` and `direction` where the data has sortable columns. The Value Help endpoint accepts a partial `q` and the applicable parent identifier. Access to images, annotations, jobs and result IDs is checked against their parent survey.
