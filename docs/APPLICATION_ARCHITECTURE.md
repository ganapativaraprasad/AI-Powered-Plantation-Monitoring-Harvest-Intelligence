# Architecture

React calls the role-scoped FastAPI API. MongoDB stores users, rotating sessions, areas, surveys, jobs, results, labels and notifications. GridFS stores the original photo binaries. Each survey keeps bounded metadata, verified candidate IDs, decisions, approved dates and its audit history in one document. Optimistic revisions prevent clients from overwriting concurrent workflow changes.

The local worker writes a persistent job and saves each image result. Service interruptions preserve completed results and mark pending work interrupted on restart. Run a single API process with this worker implementation. Gemini analysis is the existing engine, moved to `backend/fruit_engine`. It shares its original prompts, validation and SDK with the standalone Streamlit launcher. Root credentials, datasets, references and evaluation history were retained. The ignored backup ZIP contains source and documentation.

The Supervisor owns assigned survey capture and verification. The responsible Manager controls submitted survey review, rechecks, rejection, approval and approved work progress. Supported fruit evidence can be explicitly verified by a supervisor. The provider cannot approve harvesting. Tree simulations never become eligible fruit candidates.

## Farmer and farm ownership

The application now supports three personas on the same session and authorization system. Farmer accounts activate through a private, single-use link. Only the invitation digest and expiry are saved. The farmer chooses a password, which is stored as an Argon2 hash. A farmer without email can sign in using their Farmer ID.

New collections are `farmers`, `farms` and `harvest_records`. Sections are embedded inside the farm. Farmers have an organization ID, a generated business ID, and a stable association to a user. Farms belong to one farmer and record a responsible Supervisor and Manager. The database indexes normalized mobile numbers and supplied email addresses by organization for duplicate prevention. Section IDs and farm relationships are validated server side during survey creation.

New surveys, images, GridFS file metadata, jobs, analysis results and workflow notifications carry the same organization, farmer, farm and optional section context. Existing survey ownership checks still govern legacy surveys. For registered farms, staff can inspect organization records, while farmer access is restricted to the signed-in farmer's records. The assigned Manager retains approval and execution authority. Indexed organization and farm keys support history lookups.

Approval and actual completion stay in the survey plan. The work and its actual completion update together using the survey revision. The harvest view combines approved plans with separately entered historic records. It distinguishes planned dates from actual dates, converts recorded tonnes to kilograms for totals, and derives interval metrics from completed dates per farm and section. Same-day entries count as one interval observation. A median threshold provides inspection suggestions. Inspection scheduling and harvest authorization remain separate.

The standalone detection workbench is unchanged. The existing tree provider interface still controls inference in the main app. Simulation results are labelled, excluded from verification and never used for verified counts. The most recent verified count describes its source analysis and is displayed without summing overlapping images.
