import re
from pathlib import Path

from .jobs import check_artifacts, job_lock, read_json, save_json


def review(folder, number=None, decision=None):
    folder = Path(folder).resolve()
    if not re.fullmatch(r"[0-9a-f]{32}", folder.name) or not (folder / "manifest.json").is_file():
        raise ValueError("Supply the completed job directory printed by run.")
    with job_lock(folder.parent, folder.name):
        path = folder / "manifest.json"
        manifest = read_json(path)
        if manifest["job"] != folder.name or manifest.get("schema") != 1:
            raise ValueError("Unrecognized manifest")
        if number is not None:
            if decision not in {"accepted", "rejected", "pending"} or not 1 <= number <= len(manifest["clips"]):
                raise ValueError("Select an existing clip number and a valid review decision.")
            check_artifacts(folder, manifest)
            manifest["clips"][number-1]["review"] = decision
            pending = any(clip["review"] == "pending" for clip in manifest["clips"])
            manifest["status"] = "ready_for_review" if pending else "reviewed"
            save_json(path, manifest)
        return manifest

