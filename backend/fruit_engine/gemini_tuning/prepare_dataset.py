"""Create local crops, manifests, and managed-tuning JSONL without submitting a job."""

from pathlib import Path

from .dataset import audit_from, common_parser, write_pilot

if __name__ == "__main__":
    parser = common_parser(__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--gcs-prefix", help="Optional destination used for local Gemini tuning manifests")
    parser.add_argument("--train-per-class", type=int, default=30)
    parser.add_argument("--validation-per-class", type=int, default=8)
    parser.add_argument("--test-per-class", type=int, default=5)
    args = parser.parse_args()
    limits = {split: getattr(args, f"{split}_per_class") for split in ("train", "validation", "test")}
    if any(limit < 1 for limit in limits.values()):
        parser.error("Per-class caps must be positive.")
    try:
        items, report = audit_from(args)
    except ValueError as exc:
        parser.error(str(exc))
    write_pilot(items, report, args.out, args.gcs_prefix, limits)
