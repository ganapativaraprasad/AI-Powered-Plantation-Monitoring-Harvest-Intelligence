# Farmer management

The Supervisor opens **Farmers → Create Farmer**, registers farm details and sections, and can then generate a private activation link from the farmer's profile. On activation, the farmer chooses a username and password. They can then sign in with their username, email, or Farmer ID. A registration can exist without an activated login. A farm can have more than one section and every registered farm belongs to one farmer.

## Permissions and screens

| Capability | Farmer | Supervisor | Manager |
| --- | --- | --- | --- |
| Farmer directory | Own profile only | View and create within organization | View within organization |
| Farmer 360° | View and edit own contact details | View scoped profiles and edit visible registrations they created | View organization profiles |
| Farm 360° | View own farms | Register farms and edit assigned farm and section details | View organization farms |
| Account activation | Choose own password using invitation | Registering Supervisor issues link | — |
| Survey and image capture | Create and edit own drafts, correct unanalysed image details, and run supported analysis | Edit assigned staff-authored drafts and correct unanalysed image details | Inspect evidence |
| Evidence handoff | Submit observations and images for verification | Verify submitted evidence, return it to the farmer, or send a verified proposal to the Manager | Review submitted proposals |
| Harvest approval and progress | View plans and status | View plans and status | Responsible Manager decides requests, reschedules pending approved harvests and records progress |
| Harvest history | View own records | View organization records | View and enter or correct historical records |
| Model performance | — | View existing reports | View reports and record independent labels |

The Farm 360° page has Farm Details, Sections, Surveys, Images, AI Analysis and Harvests. The Farmer shell adds Overview, My Farms, My Surveys, My Harvests, Notifications and My Profile. Existing survey and Manager screens show farm context and use existing decision and job routes.

Farmers and staff can open **My Profile** to edit their details or change their password. Farmer contact edits leave the account sign-in identifier in place. **Edit Survey** is available in draft and recheck states when no analysis job is active. The section and analysis module can be edited before images are uploaded. Analyzed images and completed harvest plans remain available as historical records.

## Survey Areas

Supervisors open **Survey Areas** to explore their assigned farms. Managers can open **Land map** from **Supervisors & Areas**. Search by farm, farmer, ID, or locality and filter by farmer, district, or farm status. Select a district or village marker to see its farms, then click a parcel or select a farm in the list to view its details under the map.

A registered GPS coordinate appears as a point. To add a parcel outline, the assigned supervisor selects the farm and chooses **Import GeoJSON boundary**. Supply a Polygon or a single polygon Feature, in longitude–latitude order, with closed rings. Farms without coordinates or an outline remain in the list. Illustrative demo parcels are labeled separately on screen.

Use **Search for a place** on the map to look up a town, address, or landmark. Enter a query such as `Palakollu, Andhra Pradesh`, press **Search**, and choose a result to zoom to its location. Enter coordinates as `latitude, longitude` to jump directly to a point. **Fit mapped lands** returns the map to the farms in the current list.

Place names are searched with [Photon](https://github.com/komoot/photon) using OpenStreetMap data. The public endpoint supports occasional demo searches. Set `VITE_PLACE_SEARCH_URL` in `frontend/.env` to your Photon API URL for a dedicated service and restart Vite. The seed creates fictional farmer profiles with illustrative boundaries and sections. The local demo logins are `farmer`, `farmer2`, and `farmer3`, each with password `12345`.

## Migration

1. Back up MongoDB. Register known farmers and farms first. Confirm ownership from an authoritative record.
2. From the root run `.venv/bin/python -m backend.app.migrate_farmer_context` to list unresolved surveys. Skipping an ownership map performs no writes.
3. Create an operator-reviewed JSON map keyed by survey ID. Each value contains `farmer_id`, `farm_id` and, when documented, `section_id`. Run `.venv/bin/python -m backend.app.migrate_farmer_context --map ownership.json` to review it.
4. Stop the API worker before applying. Re-run with `--apply`. This copies validated associations to existing metadata without rewriting the image binaries. Unresolved surveys are marked for manual association and retain their legacy assignments. Repeat the dry run to confirm the migration summary.
5. Restart the API. No fabricated farmer identity, farm ownership, actual harvest date or quantity is derived from legacy records.

## Local verification

```bash
RUN_MONGO_TESTS=1 .venv/bin/python -B -m unittest discover -s backend/tests
PYTHONPATH="$PWD/backend/fruit_engine" .venv/bin/python -B -m unittest discover -s backend/fruit_engine/tests
.venv/bin/python -B -m unittest discover -s backend/tree_count/tests
npm --prefix frontend run build
node frontend/tests/farmer-browser.mjs backend/runtime/farmer-screenshots
```

The Chromium script needs Playwright and Chromium available locally. When installed outside the repository, set `PLANTATION_PLAYWRIGHT` to its module entry point. The script starts isolated servers on ports 8008 and 5178, uses a disposable MongoDB database and takes screenshots with sample data. Browser testing exercises real API and storage calls with deterministic analysis fixtures.

## Operating decisions

- Existing records without an organization ID belong to the local default organization. New user organization IDs come from trusted account provisioning. There is no organization administration screen.
- If there are multiple active Managers, select the responsible Manager at farm registration. Invitation links are handed to farmers privately by the registering Supervisor. Email delivery is not configured.
- Location suggestions come from registered farmer and farm addresses. Registration accepts a new location without creating synthetic master records.
- Historical entries are identified by an event reference within the farm. Separate sections keep independent interval histories, and the farm aggregate treats same-day entries as one cycle observation. Record partial loads together under a single historical event.
- `ORGANIZATION_TIMEZONE` controls local harvest dates and defaults to `Asia/Kolkata`.
- The directory supports organization-wide filters. Historic interval calculations read the relevant farmer or farm history before applying the display filters, so a filtered row can still show its true previous date.

## Verification results

- Backend workflow and ownership suite against isolated MongoDB databases: 11 passed.
- Fruit engine: 58 passed. Tree counting: 9 passed.
- Chromium: existing Supervisor and Manager browser workflow and new Farmer workflow passed. The new workflow covers directory registration, preserved filter state, F4 and keyboard suggestions, activation, mobile navigation, Telugu, survey creation and historical harvest entry.
- The TypeScript and Vite production build passed.
- The screenshot run produced nine images in `backend/runtime/farmer-screenshots/`. They show sample records from the browser fixture.
