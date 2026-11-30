"""Update ShaanAhamedM's Neofetch-style GitHub profile SVGs."""

import calendar
import datetime
import hashlib
import json
import os
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

USER_NAME = os.environ.get("USER_NAME", "ShaanAhamedM")
TOKEN = os.environ.get("ACCESS_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
BIRTHDAY = datetime.date(2006, 12, 6)
CACHE_DIR = "cache"
CACHE_COMMENTS = 4

# Slot widths for the 63-char Neofetch right column
AGE_SLOT = 54        # len(". Uptime:") == 9 -> 63 - 9
REPO_SLOT = 29       # len(". Repos:") == 8 -> 8 + 29 = 37 (aligns '|')
STAR_SLOT = 17       # len(" | Stars:") == 9 -> 37 + 9 + 17 = 63
COMMIT_SLOT = 27     # len(". Commits:") == 10 -> 10 + 27 = 37 (aligns '|')
FOLLOWER_SLOT = 13   # len(" | Followers:") == 13 -> 37 + 13 + 13 = 63
LOC_SLOT = 37        # len(". Lines of Code on GitHub:") == 26 -> 63 - 26


def format_plural(unit: int) -> str:
    return "s" if unit != 1 else ""


def compute_uptime(birthday: datetime.date, today: datetime.date | None = None) -> str:
    """Compute exact years, months, days elapsed since birthday."""
    if today is None:
        today = datetime.date.today()
    years = today.year - birthday.year
    months = today.month - birthday.month
    days = today.day - birthday.day
    if days < 0:
        prev_month = today.month - 1 or 12
        prev_year = today.year if today.month > 1 else today.year - 1
        days += calendar.monthrange(prev_year, prev_month)[1]
        months -= 1
    if months < 0:
        months += 12
        years -= 1
    cake = " 🎂" if (months == 0 and days == 0) else ""
    return (
        f"{years} year{format_plural(years)}, "
        f"{months} month{format_plural(months)}, "
        f"{days} day{format_plural(days)}{cake}"
    )


def graphql_request(query: str, variables: dict) -> dict:
    """Send a GraphQL request to the GitHub API."""
    if not TOKEN:
        raise RuntimeError("Missing ACCESS_TOKEN or GITHUB_TOKEN")
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "ShaanAhamedM-Profile-Updater",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if "errors" in body and "data" not in body:
        raise RuntimeError(f"GraphQL error: {body['errors']}")
    return body["data"]


def fetch_user_profile() -> tuple[str, int, int, int]:
    """Return (owner_id, followers, owned_repos_count, total_stars)."""
    query = """
    query($login: String!, $cursor: String) {
      user(login: $login) {
        id
        followers { totalCount }
        repositories(first: 100, after: $cursor, ownerAffiliations: OWNER) {
          totalCount
          nodes { stargazerCount }
          pageInfo { endCursor hasNextPage }
        }
      }
    }"""
    cursor = None
    owner_id = ""
    followers = 0
    total_repos = 0
    stars = 0
    while True:
        data = graphql_request(query, {"login": USER_NAME, "cursor": cursor})["user"]
        owner_id = data["id"]
        followers = int(data["followers"]["totalCount"])
        repos = data["repositories"]
        total_repos = int(repos["totalCount"])
        stars += sum(int(n["stargazerCount"]) for n in repos["nodes"])
        if not repos["pageInfo"]["hasNextPage"]:
            break
        cursor = repos["pageInfo"]["endCursor"]
    return owner_id, followers, total_repos, stars


def fetch_contributed_repos_count() -> int:
    """Count non-owned repositories contributed to by the user."""
    query = """
    query($login: String!) {
      user(login: $login) {
        repositoriesContributedTo(first: 1, contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]) {
          totalCount
        }
      }
    }"""
    data = graphql_request(query, {"login": USER_NAME})["user"]
    return int(data["repositoriesContributedTo"]["totalCount"])


def fetch_non_fork_repos() -> list[tuple[str, int]]:
    """Return [(nameWithOwner, default_branch_commit_count)] excluding forks."""
    query = """
    query($login: String!, $cursor: String) {
      user(login: $login) {
        repositories(first: 60, after: $cursor, isFork: false, ownerAffiliations: [OWNER, COLLABORATOR, ORGANIZATION_MEMBER]) {
          nodes {
            nameWithOwner
            defaultBranchRef {
              target {
                ... on Commit {
                  history { totalCount }
                }
              }
            }
          }
          pageInfo { endCursor hasNextPage }
        }
      }
    }"""
    result = []
    cursor = None
    while True:
        repos = graphql_request(query, {"login": USER_NAME, "cursor": cursor})["user"]["repositories"]
        for node in repos["nodes"]:
            branch = node.get("defaultBranchRef")
            commits = int(branch["target"]["history"]["totalCount"]) if branch and branch.get("target") else 0
            result.append((node["nameWithOwner"], commits))
        if not repos["pageInfo"]["hasNextPage"]:
            break
        cursor = repos["pageInfo"]["endCursor"]
    return result


def fetch_repo_loc(owner: str, repo_name: str, owner_id: str) -> tuple[int, int, int]:
    """Return (additions, deletions, my_commits) across commit history of one repo."""
    query = """
    query($owner: String!, $name: String!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        defaultBranchRef {
          target {
            ... on Commit {
              history(first: 100, after: $cursor) {
                nodes {
                  author { user { id } }
                  additions
                  deletions
                }
                pageInfo { endCursor hasNextPage }
              }
            }
          }
        }
      }
    }"""
    add_total = 0
    del_total = 0
    my_commits = 0
    cursor = None
    while True:
        repo = graphql_request(query, {"owner": owner, "name": repo_name, "cursor": cursor})["repository"]
        branch = repo.get("defaultBranchRef") if repo else None
        if not branch or not branch.get("target"):
            break
        history = branch["target"]["history"]
        for commit in history["nodes"]:
            author_user = (commit.get("author") or {}).get("user")
            if author_user and author_user.get("id") == owner_id:
                my_commits += 1
                add_total += int(commit["additions"])
                del_total += int(commit["deletions"])
        if not history["pageInfo"]["hasNextPage"]:
            break
        cursor = history["pageInfo"]["endCursor"]
    return add_total, del_total, my_commits


def update_cache_and_sum_loc(repos: list[tuple[str, int]], owner_id: str) -> tuple[int, int, int, int]:
    """Incrementally update cache/<sha256>.txt and return (loc_add, loc_del, loc_net, total_commits)."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_path = os.path.join(CACHE_DIR, hashlib.sha256(USER_NAME.encode("utf-8")).hexdigest() + ".txt")
    cached_rows: dict[str, tuple[int, int, int, int]] = {}
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            lines = f.readlines()[CACHE_COMMENTS:]
        for line in lines:
            parts = line.split()
            if len(parts) == 5:
                cached_rows[parts[0]] = (int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4]))

    header = [
        "# Cached commit & LOC stats per non-fork repository.\n",
        "# Format: <sha256(owner/repo)> <branch_commits> <my_commits> <additions> <deletions>\n",
        "# Forks are excluded to avoid scanning upstream histories.\n",
        "\n",
    ]
    new_lines = list(header)
    loc_add = 0
    loc_del = 0
    total_commits = 0

    for full_name, branch_commits in repos:
        repo_hash = hashlib.sha256(full_name.encode("utf-8")).hexdigest()
        prev = cached_rows.get(repo_hash)
        if prev and prev[0] == branch_commits:
            _, my_c, add_c, del_c = prev
        elif branch_commits == 0:
            my_c, add_c, del_c = 0, 0, 0
        else:
            owner, name = full_name.split("/", 1)
            try:
                add_c, del_c, my_c = fetch_repo_loc(owner, name, owner_id)
            except (urllib.error.URLError, RuntimeError):
                my_c, add_c, del_c = prev[1:] if prev else (0, 0, 0)
        new_lines.append(f"{repo_hash} {branch_commits} {my_c} {add_c} {del_c}\n")
        total_commits += my_c
        loc_add += add_c
        loc_del += del_c

    with open(cache_path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)

    return loc_add, loc_del, loc_add - loc_del, total_commits


def make_dots(occupied_chars: int, total_slot: int) -> str:
    """Build dot-padding string (' ... ') so occupied_chars + len(dots) == total_slot."""
    gap = max(0, total_slot - occupied_chars)
    if gap == 0:
        return ""
    if gap == 1:
        return " "
    if gap == 2:
        return "  "
    return " " + ("." * (gap - 2)) + " "


def set_svg_text(root: ET.Element, element_id: str, value: str) -> None:
    el = root.find(f".//*[@id='{element_id}']")
    if el is not None:
        el.text = value


def update_svg(
    filename: str,
    age_text: str,
    repos: int,
    contrib: int,
    stars: int,
    commits: int,
    followers: int,
    loc_add: int,
    loc_del: int,
    loc_net: int,
) -> None:
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    tree = ET.parse(filename)
    root = tree.getroot()

    repo_s = f"{repos:,}"
    contrib_s = f"{contrib:,}"
    star_s = f"{stars:,}"
    commit_s = f"{commits:,}"
    follower_s = f"{followers:,}"
    loc_net_s = f"{loc_net:,}"
    loc_add_s = f"{loc_add:,}"
    loc_del_s = f"{loc_del:,}"

    set_svg_text(root, "age_data", age_text)
    set_svg_text(root, "age_data_dots", make_dots(len(age_text), AGE_SLOT))

    repo_occupied = len(repo_s) + len(" {Contributed: ") + len(contrib_s) + len("}")
    set_svg_text(root, "repo_data", repo_s)
    set_svg_text(root, "contrib_data", contrib_s)
    set_svg_text(root, "repo_data_dots", make_dots(repo_occupied, REPO_SLOT))

    set_svg_text(root, "star_data", star_s)
    set_svg_text(root, "star_data_dots", make_dots(len(star_s), STAR_SLOT))

    set_svg_text(root, "commit_data", commit_s)
    set_svg_text(root, "commit_data_dots", make_dots(len(commit_s), COMMIT_SLOT))

    set_svg_text(root, "follower_data", follower_s)
    set_svg_text(root, "follower_data_dots", make_dots(len(follower_s), FOLLOWER_SLOT))

    loc_occupied = len(loc_net_s) + len(" ( ") + len(loc_add_s) + len("++, ") + len(loc_del_s) + len("-- )")
    set_svg_text(root, "loc_data", loc_net_s)
    set_svg_text(root, "loc_add", loc_add_s)
    set_svg_text(root, "loc_del", loc_del_s)
    set_svg_text(root, "loc_data_dots", make_dots(loc_occupied, LOC_SLOT))

    tree.write(filename, encoding="utf-8", xml_declaration=True)


def main() -> None:
    age_text = compute_uptime(BIRTHDAY)
    owner_id, followers, repos_count, stars = fetch_user_profile()
    contributed = fetch_contributed_repos_count()
    non_forks = fetch_non_fork_repos()
    loc_add, loc_del, loc_net, total_commits = update_cache_and_sum_loc(non_forks, owner_id)

    for svg_file in ("light_mode.svg", "dark_mode.svg"):
        update_svg(
            svg_file,
            age_text=age_text,
            repos=repos_count,
            contrib=contributed,
            stars=stars,
            commits=total_commits,
            followers=followers,
            loc_add=loc_add,
            loc_del=loc_del,
            loc_net=loc_net,
        )
    print(
        f"Updated SVGs: repos={repos_count} contrib={contributed} stars={stars} "
        f"commits={total_commits} followers={followers} loc={loc_net:,} (+{loc_add:,}/-{loc_del:,})"
    )


if __name__ == "__main__":
    main()
