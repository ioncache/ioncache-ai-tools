"""Allocate reservation-owned worker scratch without changing frozen review packets."""

from pathlib import Path

import development_manifest as plan
import review_ledger as review


FEATURE = "autonomous-development-worker-scratch"


def directory(assignment, job, restart=0):
    store = Path(assignment["store"])
    plan.require(store.is_absolute() and store == store.resolve(),
                 "Worker scratch needs the resolved external run store")
    identity, dispatch = assignment["id"], job["dispatch"]
    plan.require(isinstance(identity, str) and identity.isalnum() and
                 type(dispatch) is int and dispatch > 0 and type(restart) is int and restart >= 0,
                 "Worker scratch needs an assignment and positive dispatch reservation")
    path = review.safe_path(store, f"scratch/{identity}/{dispatch}/attempt-{restart}")
    root = Path(assignment["root"]).resolve()
    plan.require(not path.is_relative_to(root) and not root.is_relative_to(path),
                 "Worker scratch must remain outside the reviewed tree")
    packet = job.get("packet") or {}
    outputs = [job["result_file"], job["result_file"] + ".packet.json",
               job["result_file"] + ".candidate.json", packet.get("progress_file")]
    for value in filter(None, outputs):
        target = Path(value)
        plan.require(not any(path.is_relative_to(item) or item.is_relative_to(path)
                             for item in (target, target.resolve())),
                     "Worker scratch conflicts with a report, packet or checkpoint")
    return path


def instructions(path):
    return (f"PRIVATE SCRATCH: {path}\n"
            "Use generic intermediate filenames only inside this directory. Never use the shared host "
            "scratchpad, repository or a sibling worker's scratch. Exact assigned report, candidate, "
            "packet and checkpoint outputs keep their existing paths. Scratch is not review evidence "
            "or another review purpose. A restart's start receipt supersedes this scratch path.\n")


def allocate(assignment, job, restart=0):
    if "scratch_directory" not in job:
        return {}
    plan.require(job["scratch_directory"] == str(directory(assignment, job)),
                 "Worker scratch binding changed; restore the original generated job")
    path = directory(assignment, job, restart)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return {"scratch_directory": str(path), "scratch_instructions": instructions(path)}
