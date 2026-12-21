"""Run palm detection in the model checkout's own Python environment."""
from contextlib import nullcontext
import json
import logging
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from pydantic import Field

from .settings import ROOT
from .tree_counting import TreeResult

logger = logging.getLogger(__name__)
WORKER = Path(__file__).with_name("local_tree_worker.py")
BUNDLE = Path("output/refinement/palm_detector.json")


class LocalTreeFailure(Exception):
    def __init__(self, message: str, stop_batch: bool = False):
        super().__init__(message)
        self.stop_batch = stop_batch


class LocalTreeResult(TreeResult):
    detector_profile: str
    trees: list[dict]
    review_proposals: list[dict] = Field(default_factory=list)


class LocalTreeProvider:
    name = "local"

    def __init__(self, directory: str, python: str):
        self.directory = ROOT / Path(directory).expanduser() if directory else None
        self.python = (
            ROOT / Path(python).expanduser() if python else
            self.directory / ".venv-mps/bin/python" if self.directory else None
        )

    @property
    def configuration_error(self):
        if not self.directory:
            return "Set TREE_COUNT_LOCAL_DIR in backend/.env to enable the local tree model."
        if not (self.directory / "palm_detection/inference.py").is_file():
            return "The configured palm-detection checkout could not be found."
        if not self.python or not self.python.is_file() or not os.access(self.python, os.X_OK):
            return "The local model needs a Python environment. Check TREE_COUNT_LOCAL_PYTHON."
        required = (BUNDLE, BUNDLE.with_suffix(".pt"),
                    Path("weights/bioclip-vit-b16.bin"), Path("weights/bioclip-aerial-head.pt"))
        if any(not (self.directory / path).is_file() for path in required):
            return "The local detector bundle or BioCLIP weights are missing from palm-detection."
        return None

    def batch(self):
        return nullcontext(self)

    def committed(self):
        pass

    def analyze(self, survey_id: str, image: dict, content: bytes, *, telemetry, **kwargs) -> TreeResult:
        if error := self.configuration_error:
            raise LocalTreeFailure(error, stop_batch=True)
        with TemporaryDirectory(prefix="plantation-tree-") as scratch:
            work = Path(scratch)
            (work / "upload").write_bytes(content)
            # The worker only needs system settings and local model files.
            env = {key: os.environ[key] for key in (
                "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL"
            ) if key in os.environ}
            env.update(YOLO_OFFLINE="true", YOLO_CONFIG_DIR=str(work / "yolo"),
                       MPLCONFIGDIR=str(work / "matplotlib"))
            try:
                with telemetry.phase("local_detection", "local palm detection"):
                    process = subprocess.run(
                        [str(self.python), "-B", str(WORKER), str(self.directory), str(work), str(BUNDLE)],
                        cwd=work, env=env, capture_output=True, timeout=300, check=False,
                    )
            except subprocess.TimeoutExpired:
                raise LocalTreeFailure("The local model timed out. Try a smaller overhead image.") from None
            except OSError:
                logger.exception("Could not start the local tree model")
                raise LocalTreeFailure("The local model could not start. Check its Python environment.", True) from None
            if process.returncode == 2:
                raise LocalTreeFailure("The local model could not read this image. Use a JPEG, PNG, or WebP under 50 megapixels.")
            if process.returncode:
                logger.error("Local model exited with %s: %s", process.returncode,
                             process.stderr[-4000:].decode(errors="replace"))
                raise LocalTreeFailure("Local inference failed. Check the backend log and model setup.", True)
            prediction = json.loads((work / "result.json").read_text(encoding="utf-8"))
            if prediction["detection_limit_reached"]:
                raise LocalTreeFailure("The local detector reached its detection limit. Scan smaller sections of this image.")
            return LocalTreeResult(
                survey_id=survey_id, image_id=image["_id"], is_mock=False,
                total_tree_count=prediction["palm_count"],
                tree_counts_by_type=prediction["species_counts"],
                model_version=f"{prediction['model']} + {prediction['species_model']}",
                detector_profile=prediction["profile"], trees=prediction["palms"],
                review_proposals=prediction["review_proposals"],
                annotation_jpeg=(work / "annotation.jpg").read_bytes(),
            )
