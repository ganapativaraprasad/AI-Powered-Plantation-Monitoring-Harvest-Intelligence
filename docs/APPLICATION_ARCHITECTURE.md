# Architecture

React calls the role-scoped FastAPI API. MongoDB stores users, rotating sessions, areas, surveys, jobs, results, labels and notifications. GridFS stores the original photo binaries. Each survey keeps bounded metadata, verified candidate IDs, decisions, approved dates and its audit history in one document. Optimistic revisions prevent clients from overwriting concurrent workflow changes.

The local worker writes a persistent job and saves each image result. Service interruptions preserve completed results and mark pending work interrupted on restart. Run a single API process with this worker implementation. Gemini analysis is the existing engine, moved to `backend/fruit_engine`. It shares its original prompts, validation and SDK with the standalone Streamlit launcher. Root credentials, datasets, references and evaluation history were retained. The ignored backup ZIP contains source and documentation.

The Supervisor owns assigned survey capture and verification. The responsible Manager controls submitted survey review, rechecks, rejection, approval and approved work progress. Supported fruit evidence can be explicitly verified by a supervisor. The provider cannot approve harvesting. Tree simulations never become eligible fruit candidates.
