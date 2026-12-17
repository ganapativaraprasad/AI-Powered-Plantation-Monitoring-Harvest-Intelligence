# Implementation status

| Module | Frontend | Backend | Storage | Source / remaining integration |
| --- | --- | --- | --- | --- |
| Login, session, roles | Implemented | JWT access, rotating refresh, Argon2id, Farmer activation and scoping | MongoDB users and sessions | Demo accounts created by secure seed; configure HTTPS and auth MongoDB for deployment |
| Supervisor overview and survey areas | Implemented | Scoped area and survey lists | MongoDB | Seeded portfolio and actual survey states; section map is schematic |
| Upload and progress | Implemented | Authenticated multipart, per-image processing, failure retry | GridFS originals, MongoDB metadata/jobs | Actual files; single local worker |
| AI results and fruit details | Implemented | Existing Gemini engine with batch, same-bunch views, manual crops and verification controls | MongoDB results | Actual engine; separate marked demo examples |
| Tree counting screens | Implemented | Replaceable Gemini or mock provider, status and result contract | MongoDB results and GridFS annotations | Independent detection model remains separate |
| Supervisor review and reinspection | Implemented | Candidate verification, draft, submit and return | MongoDB review and history | Actual workflow state |
| Manager reports, review and decisions | Implemented | Scoped portfolio, comments, recheck, rejection and approval | MongoDB | Actual workflow state, optional demo data |
| Approved harvest plans and notifications | Implemented | Explicit approval, execution progress and notifications | MongoDB | Actual workflow records |
| Model Performance | Implemented | Independently verified per-task metrics and paired harvest timing | MongoDB | No field accuracy claimed; full local dataset benchmarks remain in the Streamlit workbench |
| Navigation language | Partial | Not applicable | Session-only interface preference | English/Telugu navigation and selected headings, with English workflow forms and content |
| Tree health and flight planning | Placeholder context | No leaf/trunk inference, flight dispatch or live maps | Seeded section and plan metadata | Production geodata and services need separate integration |

## Verification

- The original V6 test suite passed before and after the move (55 tests each).
- Two API integration tests on real local MongoDB and GridFS covered both roles, session renewal, unauthorized actions, image upload and retrieval, deterministic same-bunch inference, mock tree counting, verification, recheck, resubmission, approval, execution and notifications.
- The Edge smoke covered both logins, protected routes, role navigation, survey creation, browser image upload, mock-job progress and results, manager screens, evaluation empty states and a narrow mobile viewport. The API workflow test exercised approval and recheck transitions.
- The same T2 photo was checked against the backup source and moved engine. Both returned Gemini 3.5 Flash-Lite, already harvested, and not-applicable readiness and timing. A separate authenticated upload through FastAPI ran the real Gemini adapter and persisted the completed result with the same harvest status and disposition.
- The React TypeScript and Vite production build passed.

No verified operational accuracy percentages were generated. The survey plan illustrates section layout and flight parameters without dispatching a drone. Background jobs are stored but use a single local worker. The development database and secrets remain local. No GitHub push or deployment was performed.

## Farmer management enhancement

| Module | Status |
| --- | --- |
| Farmer and farm registry | Organization directory, Supervisor registration, scoped profile, farm details and optional sections, photo storage |
| Farmer sign-in | Single-use invitation, existing Argon2 and session machinery, mobile workspace |
| Value Help | Debounced suggestions, keyboard and touch dialog controls, dependent selections and paginated lookup |
| Farm evidence | Context-bound surveys, GridFS photos and annotations, job and result history, Farmer submission and Supervisor review |
| Harvest intelligence | Manager approval, actual completion, historical records with correction history, interval metrics and inspection indicators |
| Migration | Dry-run by default, explicit ownership mapping, unresolved record reporting |
