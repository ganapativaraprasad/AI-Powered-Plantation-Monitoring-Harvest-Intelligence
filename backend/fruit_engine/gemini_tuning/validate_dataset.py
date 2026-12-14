"""Print actual COCO and post-audit counts without making cloud requests."""

import json

from .dataset import audit_from, common_parser

if __name__ == "__main__":
    parser = common_parser(__doc__)
    try:
        _, report = audit_from(parser.parse_args())
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
