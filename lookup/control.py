"""Local operator controls; no administrative HTTP endpoints are exposed."""
import argparse
import json
import re

from .auth import Authenticator
from .config import load_config
from .jobs import JobStore


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["open", "drain", "status", "url", "validate-share"])
    args = parser.parse_args()
    cfg, store = load_config(), JobStore(load_config())
    if args.action == "open":
        store.set_flag("draining", "0")
    elif args.action == "drain":
        store.set_flag("draining", "1")
        print("Saving current work and stopping the queue.")
    elif args.action == "validate-share":
        if cfg.auth_mode != "cloudflare":
            raise SystemExit("Sharing requires LOOKUP_AUTH_MODE=cloudflare.")
        Authenticator(cfg)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,63}", cfg.public_hostname):
            raise SystemExit("Configure LOOKUP_PUBLIC_HOSTNAME as lookup.yourdomain.com.")
        print("Public authentication configuration is present. Verify Access policies before inviting testers.")
    elif args.action == "url":
        print("https://" + cfg.public_hostname if cfg.auth_mode == "cloudflare" else f"http://localhost:{cfg.web_port}")
    else:
        with store.connection() as db:
            counts = {row[0]: row[1] for row in db.execute("SELECT status,COUNT(*) FROM jobs GROUP BY status")}
        print(json.dumps({"worker": store.worker_status(), "jobs": counts}))


if __name__ == "__main__":
    main()
