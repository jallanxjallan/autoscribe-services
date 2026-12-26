from pathlib import Path
import runpy
import socket
import sys

app = Path("/opt/autoscribe/production/cloudflare/app")
sys.path.insert(0, str(app))
from asc import worker_bridge

original_accepted = worker_bridge.accepted
original_project = worker_bridge.Configuration.project
DISPATCH_PROJECT = "autoscribe-production-canary"
DISPATCH_ORIGIN = "dispatch-production"


def dispatch_project(configuration, notice):
    # The existing Dispatch proof is the authenticated project/origin binding.
    # The worker wire separately enforces commit identity and slug-named Markdown.
    worker_bridge.require(
        (notice["project_id"], notice["origin_id"]) == (DISPATCH_PROJECT, DISPATCH_ORIGIN),
        "ingress_not_authorized",
    )
    return original_project(configuration, notice)


worker_bridge.Configuration.project = dispatch_project

def launch(job_id):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(2)
        connection.connect("/run/autoscribe-prod-handoff.sock")
        connection.sendall(job_id.encode("ascii") + b"\n")
        with connection.makefile("rb") as stream:
            if stream.readline(10) != b"queued\n":
                raise OSError("Production handoff not confirmed")

def accept(ledger, config, raw, authorization):
    return original_accepted(ledger, config, raw, authorization, launch=launch)

worker_bridge.accepted = accept
worker_bridge.PORT = 8767
entrypoint = str(app / "bin/asc")
sys.argv = [entrypoint, "worker-bridge", "serve"]
runpy.run_path(entrypoint, run_name="__main__")
