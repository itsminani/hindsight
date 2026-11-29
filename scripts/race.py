# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.28"]
# ///
"""The credits race, live: fire many report requests at the same moment and show none oversell.

What it does, against a RUNNING local Hindsight (docker compose up -d):
  1. signs up a brand-new user, who gets a personal plan with 3 credits
  2. creates a portfolio with one sold lot (a report on it costs 1 credit)
  3. releases N requests at the same instant (a barrier), each with its own Idempotency-Key,
     so the server sees N different requests all trying to spend the same 3 credits
  4. prints how many were accepted (202) and refused (402), and the plan's balances afterwards

Expected: exactly 3 accepted, N - 3 refused, and available + held + charged still adds up to 3.
Why it holds: each request locks the plan row (SELECT ... FOR UPDATE) before checking and holding
credits, so the requests take turns (service/reports.py, repositories/postgres.py).

Run it:   python -m uv run scripts/race.py            (or: python -m uv run scripts/race.py --requests 50)
"""

import argparse
import sys
import threading
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import httpx

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def main() -> None:
    """Set up a fresh user, run the race, print the verdict (exit code 1 if anything oversold)."""
    parser = argparse.ArgumentParser(description="Fire simultaneous report requests at one plan.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="a LOCAL Hindsight API")
    parser.add_argument("--requests", type=int, default=20, help="how many requests to fire at once")
    args = parser.parse_args()
    if urlparse(args.base_url).hostname not in LOCAL_HOSTS:
        sys.exit(f"refusing to run against {args.base_url}: local servers only (this creates data)")

    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        headers, portfolio_id, lot_id = _set_up(client)
        before = client.get("/plans/me", headers=headers).json()
        print(f"Plan before: {before['creditsAvailable']} credits available, {before['creditsHeld']} held")
        print(f"Firing {args.requests} report requests at the same moment...")

        start = threading.Barrier(args.requests)

        def request_report(_: int) -> int:
            """Wait for every thread to be ready, then ask for a report (a new Idempotency-Key each)."""
            start.wait()
            response = client.post(
                f"/portfolios/{portfolio_id}/hindsight-reports",
                json={"positionIds": [lot_id]},
                headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
            )
            return response.status_code

        with ThreadPoolExecutor(max_workers=args.requests) as pool:
            statuses = Counter(pool.map(request_report, range(args.requests)))
        after = client.get("/plans/me", headers=headers).json()

    print(f"  202 accepted: {statuses.get(202, 0)}")
    print(f"  402 refused (not enough credits): {statuses.get(402, 0)}")
    other = {code: n for code, n in statuses.items() if code not in (202, 402)}
    if other:
        print(f"  other: {other}")
    print(f"Plan after: {after['creditsAvailable']} available, {after['creditsHeld']} held")
    total = before["creditsAvailable"] + before["creditsHeld"]
    oversold = statuses.get(202, 0) > total or after["creditsAvailable"] < 0
    print("OVERSOLD: more reports accepted than credits!" if oversold else "Not oversold: one credit per report.")
    sys.exit(1 if oversold or other else 0)


def _set_up(client: httpx.Client) -> tuple[dict[str, str], str, str]:
    """A new user (3 starter credits), a portfolio, and one sold lot. Returns (auth header, ids)."""
    email = f"race-{uuid.uuid4().hex[:8]}@example.com"
    signed_up = client.post("/auth/signup", json={"email": email, "password": f"race-{uuid.uuid4().hex}"})
    signed_up.raise_for_status()
    headers = {"Authorization": f"Bearer {signed_up.json()['accessToken']}"}
    portfolio = client.post("/portfolios", json={"name": "Race demo"}, headers=headers).json()
    lot = client.post(
        f"/portfolios/{portfolio['id']}/positions",
        json={"ticker": "AAPL", "shares": 10, "buyDate": "2016-01-04", "sellDate": "2018-01-02"},
        headers=headers,
    ).json()
    print(f"New user {email} with a sold AAPL lot.")
    return headers, portfolio["id"], lot["id"]


if __name__ == "__main__":
    main()
