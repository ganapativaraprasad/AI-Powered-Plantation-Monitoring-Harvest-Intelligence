"""Run palm detection in the model checkout's own Python environment."""
from contextlib import nullcontext
import json
import logging
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic, sleep

from pydantic import Field
from backend.tree_count.telemetry import AnalysisStopped

from .local_tree_worker import PROGRESS, SPECIES_ENCODER, species_head
from .settings import ROOT
from .tree_counting import TreeResult

logger = logging.getLogger(__name__)
WORKER = Path(__file__).with_name("local_tree_worker.py")
BUNDLE = Path("output/refinement/palm_detector.json")
INFERENCE_TIMEOUT = 300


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
        self._lock = Lock()
        self._worker = None
        self._scratch = None

    @property
    def configuration_error(self):
        if not self.directory:
            return "Set TREE_COUNT_LOCAL_DIR in backend/.env to enable the local tree model."
        if not (self.directory / "palm_detection/inference.py").is_file():
            return "The configured palm-detection checkout could not be found."
        if not self.python or not self.python.is_file() or not os.access(self.python, os.X_OK):
            return "The local model needs a Python environment. Check TREE_COUNT_LOCAL_PYTHON."
        required = (self.directory / BUNDLE, self.directory / BUNDLE.with_suffix(".pt"),
                    self.directory / SPECIES_ENCODER, species_head(self.directory))
        if any(not path.is_file() for path in required):
            return "The local detector bundle or BioCLIP weights are missing from palm-detection."
        return None

    def batch(self):
        return nullcontext(self)

    def committed(self):
        pass

    def prewarm(self):
        if self.configuration_error:
            return
        with self._lock:
            try:
                self._start_worker()
            except LocalTreeFailure:
                # The API can still serve other routes and retry startup on demand.
                pass

    def close(self):
        with self._lock:
            self._stop_worker()

    def _start_worker(self):
        if self._worker is not None and self._worker.poll() is None:
            return
        self._stop_worker()
        self._scratch = TemporaryDirectory(prefix="plantation-palm-worker-")
        work = Path(self._scratch.name)
        # The worker only needs system settings and local model files.
        env = {key: os.environ[key] for key in (
            "PATH", "HOME", "USERPROFILE", "USERNAME", "SYSTEMROOT",
            "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL"
        ) if key in os.environ}
        env.update(YOLO_OFFLINE="true", YOLO_CONFIG_DIR=str(work / "yolo"),
                   MPLCONFIGDIR=str(work / "matplotlib"))
        try:
            (work / "yolo").mkdir()
            with (work / "worker.log").open("wb") as log:
                self._worker = subprocess.Popen(
                    [str(self.python), "-B", "-u", str(WORKER), str(self.directory), str(work), str(BUNDLE)],
                    cwd=work, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except OSError:
            self._stop_worker()
            logger.exception("Could not start the local tree model")
            raise LocalTreeFailure("The local model could not start. Check its Python environment.", True) from None

    def _stop_worker(self):
        if self._worker is not None:
            worker = self._worker
            try:
                worker.stdin.close()
            except OSError:
                pass
            try:
                worker.wait(timeout=2)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    # A venv launcher can own a separate Python process on Windows.
                    try:
                        subprocess.run(["taskkill.exe", "/pid", str(worker.pid), "/t", "/f"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                                       creationflags=subprocess.CREATE_NO_WINDOW, check=False)
                    except (OSError, subprocess.TimeoutExpired):
                        logger.exception("Could not terminate the local palm worker process tree")
                if worker.poll() is None:
                    worker.kill()
                worker.wait(timeout=5)
            self._worker = None
        if self._scratch is not None:
            self._scratch.cleanup()
            self._scratch = None

    def _worker_failed(self):
        if self._scratch is not None:
            try:
                with (Path(self._scratch.name) / "worker.log").open("rb") as log:
                    end = log.seek(0, os.SEEK_END)
                    log.seek(max(0, end - 4000))
                    logger.error("Local palm worker failed: %s", log.read().decode(errors="replace"))
            except OSError:
                logger.exception("Could not read the local palm worker log")
        self._stop_worker()
        return LocalTreeFailure("Local inference failed. Check the backend log and model setup.", True)

    def _infer(self, work: Path, telemetry):
        with self._lock, telemetry.phase("local_detection", "local palm detection"):
            self._start_worker()
            try:
                self._worker.stdin.write((json.dumps(str(work)) + "\n").encode("utf-8"))
                self._worker.stdin.flush()
            except OSError:
                raise self._worker_failed() from None

            deadline = monotonic() + INFERENCE_TIMEOUT
            next_phase = 0
            while True:
                try:
                    telemetry.check_stop()
                except AnalysisStopped:
                    self._stop_worker()
                    raise
                while next_phase < len(PROGRESS) and (work / PROGRESS[next_phase][0]).is_file():
                    try:
                        telemetry.on_stage(PROGRESS[next_phase][1])
                    except Exception:
                        self._stop_worker()
                        raise
                    next_phase += 1
                if (work / "complete").is_file():
                    return
                if (work / "invalid_image").is_file():
                    raise LocalTreeFailure("The local model could not read this image. Use a JPEG, PNG, or WebP under 50 megapixels.")
                if self._worker.poll() is not None:
                    raise self._worker_failed()
                if monotonic() >= deadline:
                    self._stop_worker()
                    raise LocalTreeFailure("The local model timed out. Try a smaller overhead image.")
                sleep(0.05)

    def analyze(self, survey_id: str, image: dict, content: bytes, *, telemetry, **kwargs) -> TreeResult:
        if error := self.configuration_error:
            raise LocalTreeFailure(error, stop_batch=True)
        with TemporaryDirectory(prefix="plantation-tree-") as scratch:
            work = Path(scratch)
            (work / "upload").write_bytes(content)
            self._infer(work, telemetry)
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
