#!/usr/bin/env python3
"""Request a Codex review for a pull request when the two-round budget allows it.

Canonical copy: dmfenton/platform tools/review-kit/files/scripts/request-review.py. Every repository
gets an identical copy through `tools/review-kit/review_kit.py sync`; never edit a copy, change the
canonical file and sync (tools/review-kit/README.md).

Run without --request to print the decision. With --request it posts `@codex review` only when
the PR is open, ready (not a draft), targets the base branch, and the rules below allow a round.
With --gate it dispatches the Codex review gate for the PR through the REST API (`gh workflow run`
needs GraphQL, which Claude cloud sessions lack), for the step after the final round.
Counting follows the gate's README: only completed Codex outcomes consume the budget. A trigger
comment that Codex never completed does not, so a failed attempt can be requested again. A round
that reported no P0/P1 finding is final, as in the gate, so no further round is requested.
A request stops counting as pending once Codex answers it without a review (for example a setup
error) or once it has gone unanswered for PENDING_TIMEOUT, so a lost request never blocks forever.
A round on a stale head does not count: when the reviewed commit is already on the base branch or
was the head of another merged PR, Codex reviewed work that had already landed, not this PR's
change (platform#970: tasks#1340 opened on the squash-merged tip of #1336 after a rejected push).
With --request, run from a checkout of the PR's repository, the script also refuses when the PR's
head is not this checkout's HEAD, so an unpushed change never spends a round on an old head.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

Json = dict[str, Any]

BOTS = {"chatgpt-codex-connector", "chatgpt-codex-connector[bot]"}
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
ROUND_BUDGET = 2  # limit: dmfenton/codex-review-gate two-round review policy (README)
RECEIPT = re.compile(r"Reviewed commit:\*\*\s*`([0-9a-f]{7,40})`")
STATE = re.compile(r"<!-- codex-review-state:v1 (\{.*?\}) -->")
SUMMARY = "<!-- codex-pull-request-review-summary -->"
REPORT = "### \U0001f4a1 Codex Review"
BLOB = re.compile(r"/blob/([0-9a-f]{40})/[^\s#]+#L\d+")
ORIGIN = re.compile(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$")
BLOCKING = re.compile(r"\[(P0|P1)( Badge)?\]", re.IGNORECASE)
ACTIVE = {"running", "queued", "pending", "in_progress"}
# Codex acknowledges a request within seconds and finishes a review in about two minutes.
# limit: observed on chef#404-#410 (2026-11-14/15); an hour with no answer means it was lost.
PENDING_TIMEOUT = timedelta(hours=1)
RETRYABLE = {"failed", "error", "errored", "cancelled", "canceled", "timed_out"}
GATE_WORKFLOW = "codex-p1-gate.yml"
GATE_HINT = "python3 scripts/request-review.py <PR> --gate"


@dataclass(frozen=True)
class Outcome:
    commit: str
    at: str
    blocking: bool


def _bot(item: Json) -> bool:
    return item["user"]["login"] in BOTS


def _blocking(text: str) -> bool:
    return BLOCKING.search(text) is not None


def _summary_state(comment: Json) -> Json:
    match = STATE.search(comment["body"])
    state: Json = json.loads(match[1]).get("code_review") or {} if match else {}
    return state


def _review_outcomes(reviews: list[Json], review_comments: list[Json]) -> list[Outcome]:
    outcomes = []
    for review in filter(_bot, reviews):
        findings = [
            c["body"] for c in review_comments if c.get("pull_request_review_id") == review["id"]
        ]
        blocking = _blocking(review.get("body") or "") or any(map(_blocking, findings))
        outcomes.append(Outcome(review["commit_id"], review.get("submitted_at") or "", blocking))
    return outcomes


def _comment_outcome(comment: Json) -> Outcome | None:
    """A clean-review receipt, or a findings report bound by its blob links to one commit."""
    body = comment["body"]
    receipt = RECEIPT.search(body)
    if receipt:
        return Outcome(receipt[1], comment["created_at"], _blocking(body))
    commits = set(BLOB.findall(body))
    if body.lstrip().startswith(REPORT) and len(commits) == 1:
        return Outcome(commits.pop(), comment["created_at"], _blocking(body))
    return None


def _summary_outcome(comment: Json) -> Outcome | None:
    """A finding-free review recorded only by the persistent summary (plus a thumbs-up)."""
    state = _summary_state(comment)
    if state.get("status") != "completed" or state.get("has_any_findings") is not False:
        return None
    at = comment.get("updated_at") or comment["created_at"]
    return Outcome(state.get("commit_sha") or "", at, False) if state.get("commit_sha") else None


def _same_commit(a: str, b: str) -> bool:
    return a.startswith(b) or b.startswith(a)


def _summary_rounds(bot_comments: list[Json], counted: list[Outcome]) -> list[Outcome]:
    """Clean summaries whose commit no explicit outcome already covers (duplicate artifacts)."""
    summaries = [c for c in bot_comments if SUMMARY in c["body"]]
    found = [o for o in map(_summary_outcome, summaries) if o]
    return [o for o in found if not any(_same_commit(o.commit, r.commit) for r in counted)]


def completed_rounds(
    reviews: list[Json], comments: list[Json], review_comments: list[Json]
) -> list[Outcome]:
    """Every completed Codex outcome the gate recognizes, oldest first."""
    bot_comments = [c for c in comments if _bot(c)]
    reports = [c for c in bot_comments if SUMMARY not in c["body"]]
    rounds = _review_outcomes(reviews, review_comments)
    rounds += [o for o in map(_comment_outcome, reports) if o]
    rounds += _summary_rounds(bot_comments, rounds)
    return sorted(rounds, key=lambda r: r.at)


def summary_status(comments: list[Json]) -> tuple[str, str]:
    """(status, updated_at) of the connector's persistent summary, or ("", "")."""
    summaries = [c for c in comments if _bot(c) and SUMMARY in c["body"]]
    if not summaries:
        return "", ""
    latest = summaries[-1]
    status = str(_summary_state(latest).get("status") or "")
    if not status and "**Running**" in latest["body"]:
        status = "running"
    return status.lower(), latest.get("updated_at") or latest["created_at"]


def _round_block(head: str, rounds: list[Outcome]) -> str | None:
    if len(rounds) >= ROUND_BUDGET:
        return (
            "Review budget spent (two completed Codex rounds). Fix agreed P0/P1 blockers, rerun "
            "checks, resolve those threads, dispatch the gate "
            f"({GATE_HINT}), and merge. "
            "Never request a third review."
        )
    if any(_same_commit(head, r.commit) for r in rounds):
        return "This head already has a completed Codex review. Do not request it again."
    if rounds and not rounds[-1].blocking:
        return (
            "The last Codex round reported no P0/P1 finding, so it was the final round. Later "
            "commits merge on the gate's descendant rule; dispatch the gate "
            f"({GATE_HINT}) instead of requesting again."
        )
    return None


def _trusted_request(comment: Json, after: str) -> bool:
    return (
        not _bot(comment)
        and "@codex review" in comment["body"]
        and comment.get("author_association") in TRUSTED
        and comment["created_at"] > after
    )


def _parse(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _unanswered(request: Json, comments: list[Json], now: datetime) -> bool:
    """Still waiting: no Codex comment since the request, and not yet timed out."""
    answered = any(_bot(c) and c["created_at"] > request["created_at"] for c in comments)
    return not answered and now - _parse(request["created_at"]) < PENDING_TIMEOUT


def _activity_block(rounds: list[Outcome], comments: list[Json], now: datetime) -> str | None:
    status, status_at = summary_status(comments)
    if status in ACTIVE:
        return "A Codex review is already running. Wait for it."
    last_done = max((r.at for r in rounds), default="")
    requests = [c for c in comments if _trusted_request(c, last_done)]
    retry = bool(requests) and status in RETRYABLE and status_at > requests[-1]["created_at"]
    if requests and not retry and _unanswered(requests[-1], comments, now):
        return (
            "A review request is already pending. Wait for Codex; it is treated as lost and can "
            "be requested again if Codex has not answered within an hour."
        )
    return None


def decision(
    head: str,
    reviews: list[Json],
    comments: list[Json],
    review_comments: list[Json],
    now: datetime | None = None,
    stale: Iterable[str] = (),
) -> tuple[bool, str]:
    """Whether a round may be requested; `stale` names reviewed commits that do not count."""
    landed = list(stale)
    done = completed_rounds(reviews, comments, review_comments)
    # A stale round still answered the request before it; only the budget leaves it out.
    rounds = [r for r in done if not any(_same_commit(r.commit, s) for s in landed)]
    current = now or datetime.now(UTC)
    block = _round_block(head, rounds) or _activity_block(done, comments, current)
    if block:
        return False, block
    return True, f"Ready for review round {len(rounds) + 1}/{ROUND_BUDGET}."


def gh(*args: str) -> Any:
    return json.loads(subprocess.check_output(["gh", *args], text=True))


def landed_elsewhere(repo: str, pr: int, base: str, commit: str) -> str | None:
    """Why a reviewed commit is not this PR's work, or None when it is.

    A commit already on the base branch, or the head of another PR merged into it, was
    reviewed as work that had already landed (a PR opened after a rejected push still points at
    the previous, merged branch tip), so its round reviewed none of this PR's change.
    """
    try:
        pulls = gh("api", f"repos/{repo}/commits/{commit}/pulls")
        status = gh("api", f"repos/{repo}/compare/{base}...{commit}").get("status")
    except subprocess.CalledProcessError:
        return None  # an unreadable commit (force-pushed away) keeps counting, as before
    for other in pulls:
        # Only a PR merged into the base counts: one merged into a feature branch has not landed.
        target = (other.get("base") or {}).get("ref")
        if other.get("number") != pr and other.get("merged_at") and target == base:
            return f"it is the already-merged #{other['number']}"
    if status in {"behind", "identical"}:
        return f"it is already on {base}"
    return None


def stale_rounds(repo: str, pr: int, base: str, rounds: list[Outcome]) -> dict[str, str]:
    """Reviewed commit -> reason, for every completed round that reviewed landed work."""
    found = {}
    for commit in dict.fromkeys(r.commit for r in rounds):
        reason = landed_elsewhere(repo, pr, base, commit)
        if reason:
            found[commit] = reason
    return found


def local_head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def head_problem(pr_head: str, local: str) -> str | None:
    """Refuse to spend a round when the PR does not point at this checkout's commit."""
    if not local or local == pr_head:
        return None
    return (
        f"The PR's head is {pr_head[:12]} but this checkout's HEAD is {local[:12]}. Push HEAD "
        "first (a rejected push leaves the PR on an old commit, which Codex would review instead "
        "of your change), or run from the PR branch's checkout."
    )


def origin_repo() -> str:
    """The repository's current owner/name, looked up over REST from the origin remote.

    A clone made before a rename keeps the old name in its remote; git pushes follow GitHub's
    redirect but API paths built from that name do not, so ask the API for `full_name`.
    `gh repo view` needs GraphQL, which cloud sessions lack.
    """
    url = subprocess.check_output(["git", "remote", "get-url", "origin"], text=True).strip()
    match = ORIGIN.search(url)
    if not match:
        raise SystemExit("Cannot read owner/name from the origin remote; pass --repo.")
    return canonical_repo(match[1])


def canonical_repo(remote: str) -> str:
    """`full_name` for the remote's owner/name, which follows a rename; a clear hint if it fails."""
    lookup = subprocess.run(
        ["gh", "api", f"repos/{remote}", "--jq", ".full_name"], capture_output=True, text=True
    )
    name = lookup.stdout.strip()
    if lookup.returncode or not name:
        raise SystemExit(
            f"Cannot look up {remote} (the origin remote) through the GitHub API. If the "
            "repository was renamed, pass --repo <owner>/<current name> or update the remote "
            "with `git remote set-url origin <new URL>`."
        )
    if name != remote:
        print(f"The origin remote names {remote}; using its current name {name}.")
    return name


def pages(resource: str) -> list[Json]:
    return [item for page in gh("api", "--paginate", "--slurp", resource) for item in page]


def gate_dispatch(repo: str, pr: int, ref: str) -> list[str]:
    """The REST workflow dispatch for the gate; works with only a REST token (cloud sessions)."""
    endpoint = f"repos/{repo}/actions/workflows/{GATE_WORKFLOW}/dispatches"
    return [
        "gh",
        "api",
        "-X",
        "POST",
        endpoint,
        "-f",
        f"ref={ref}",
        "-f",
        f"inputs[pr_number]={pr}",
    ]


def inbox_route(repo: str, pr: str) -> str:
    """The laptop approval inbox's request-review step (dmfenton/machine), which posts the
    request with the laptop's gh, signed in as the owner. lilserver queues it this way."""
    return (
        " On lilserver, queue it for the laptop instead (no tap; run in the background from a "
        "dmfenton/machine checkout): python3 scripts/approval-request.py submit --queue "
        f'lilserver --action request-review --arg {repo} --arg {pr} --why "<why now>"'
    )


def requester_problem(user: Json | None, repo: str = "<owner>/<repo>", pr: int = 0) -> str | None:
    """Codex answers a request only from a person with a Codex account. A GitHub App
    or bot token (a runner host's, say) gets "create a Codex account" instead, so the
    request is refused here, before it posts, with the fix named."""
    route = inbox_route(repo, str(pr) if pr else "<PR>")
    if user is None:
        return (
            "gh is not signed in as a person (an App or bot token cannot read /user); "
            "Codex ignores requests from bots. Request from a checkout where `gh` is "
            "signed in as the repository owner." + route
        )
    login = str(user.get("login", ""))
    if user.get("type") == "Bot" or login.endswith("[bot]"):
        return (
            f"gh is signed in as the bot {login}; Codex ignores requests from bots. "
            "Request from a checkout where `gh` is signed in as the repository owner." + route
        )
    return None


def signed_in_user() -> Json | None:
    try:
        user = gh("api", "user")
    except subprocess.CalledProcessError:
        return None
    return user if isinstance(user, dict) else None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("pr", type=int)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--request", action="store_true", help="post the request when eligible")
    action.add_argument(
        "--gate", action="store_true", help="dispatch the Codex review gate for this PR (REST)"
    )
    parser.add_argument("--repo", help="owner/name; defaults to the current checkout's repository")
    parser.add_argument("--base", default="main", help="required base branch (default main)")
    return parser.parse_args()


def review_allowed(repo: str, number: int, base: str, head: str) -> bool:
    """Print the decision for a round on `head`, counting only rounds on this PR's own work."""
    reviews = pages(f"repos/{repo}/pulls/{number}/reviews?per_page=100")
    comments = pages(f"repos/{repo}/issues/{number}/comments?per_page=100")
    review_comments = pages(f"repos/{repo}/pulls/{number}/comments?per_page=100")
    stale = stale_rounds(repo, number, base, completed_rounds(reviews, comments, review_comments))
    for commit, reason in stale.items():
        print(f"Not counting the Codex round on {commit[:12]}: {reason}, not this PR's change.")
    landed_head = landed_elsewhere(repo, number, base, head)
    if landed_head:
        print(
            f"The PR's head {head[:12]} is not this PR's change: {landed_head}. Push the branch "
            "with the change (a rejected push leaves the PR on the old tip), then request again."
        )
        return False
    allowed, message = decision(head, reviews, comments, review_comments, stale=stale)
    print(message.replace("<PR>", str(number)))
    return allowed


def post_request(repo: str, number: int, head: str, local: str) -> int:
    """Post `@codex review` unless the checkout or the signed-in user would waste the round."""
    problem = head_problem(head, local) or requester_problem(signed_in_user(), repo, number)
    if problem:
        print(problem)
        return 1
    endpoint = f"repos/{repo}/issues/{number}/comments"
    post = ["gh", "api", "--method", "POST", endpoint, "-f", "body=@codex review", "--silent"]
    subprocess.run(post, check=True)
    print(f"Requested Codex review on {repo}#{number}.")
    return 0


def main() -> int:
    args = parse_args()
    repo = args.repo or origin_repo()
    # Only a checkout of the PR's repository has a HEAD to compare; --repo runs (the laptop's
    # guarded request-review, from an empty directory) skip the check.
    local = "" if args.repo else local_head()
    pr = gh("api", f"repos/{repo}/pulls/{args.pr}")
    if pr["state"] != "open" or pr["base"]["ref"] != args.base:
        print(f"Review requests require an open PR targeting {args.base}.")
        return 1
    if args.gate:
        subprocess.run(gate_dispatch(repo, args.pr, args.base), check=True)
        print(f"Dispatched the Codex review gate for {repo}#{args.pr} on {args.base}.")
        return 0
    if pr["draft"]:
        ready = f"gh api -X POST repos/{repo}/pulls/{args.pr}/ccr/ready_for_review"
        print(
            f"PR is a draft. When it is ready, mark it ready (`gh pr ready {args.pr}`; "
            f"in a Claude cloud session `{ready}`) and request again."
        )
        return 1
    if not review_allowed(repo, args.pr, args.base, pr["head"]["sha"]):
        return 1
    return post_request(repo, args.pr, pr["head"]["sha"], local) if args.request else 0


if __name__ == "__main__":
    raise SystemExit(main())
