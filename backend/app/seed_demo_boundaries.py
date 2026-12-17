"""Add illustrative map parcels to existing fictional local demo farms."""
from .database import connect
from .settings import Settings


# These polygons are illustrative fixtures, not cadastral or surveyed boundaries.
DEMO_PARCELS = {
    "FARM-DEMO-001": [(81.6570, 16.5576), (81.6596, 16.5581), (81.6600, 16.5564), (81.6575, 16.5560)],
    "FARM-DEMO-002": [(81.6642, 16.5517), (81.6660, 16.5522), (81.6663, 16.5507), (81.6645, 16.5503)],
    "FARM-DEMO-003": [(81.6752, 16.5581), (81.6783, 16.5588), (81.6787, 16.5569), (81.6755, 16.5564)],
    "FARM-DEMO-004": [(81.6472, 16.5524), (81.6493, 16.5529), (81.6497, 16.5513), (81.6475, 16.5510)],
}


def add_demo_boundaries(db):
    updated = 0
    for ident, corners in DEMO_PARCELS.items():
        result = db.farms.update_one(
            {"_id": ident, "organization_id": "local", "source": "demo_seed", "boundary": None,
             "latitude": None, "longitude": None},
            {"$set": {"boundary": {"type": "Polygon", "coordinates": [[*corners, corners[0]]]},
                      "boundary_source": "demo", "boundary_version": 1}})
        updated += result.modified_count
    return updated


if __name__ == "__main__":
    settings = Settings()
    with connect(settings) as client:
        print("Demo parcels added:", add_demo_boundaries(client[settings.database]))
