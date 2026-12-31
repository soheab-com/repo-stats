REPO = """
fragment Repo on Repository {
  nameWithOwner url description pushedAt stargazerCount forkCount isPrivate
  issues(states: OPEN) { totalCount }
  pullRequests(states: OPEN) { totalCount }
  defaultBranchRef { target { ... on Commit { oid history { totalCount } } } }
}
"""

OWNER = f"""
query($owner: String!) {{
  repositoryOwner(login: $owner) {{
    repositories(first: 100, privacy: PUBLIC, isFork: false, isArchived: false, ownerAffiliations: OWNER,
                 orderBy: {{field: PUSHED_AT, direction: DESC}}) {{
      nodes {{ ...Repo }}
    }}
  }}
}}
{REPO}"""

STARS = """
query($owner: String!, $name: String!, $before: String) {
  repository(owner: $owner, name: $name) {
    stargazers(last: 100, before: $before) {
      pageInfo { hasPreviousPage startCursor }
      edges { starredAt node { login } }
    }
  }
}
"""

FORKS = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) { forks(last: 100) { nodes { createdAt owner { login } } } }
}
"""

COMMITS = """
query($owner: String!, $name: String!, $since: GitTimestamp!, $after: String) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { target { ... on Commit {
      history(first: 100, since: $since, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { committedDate }
      }
    } } }
  }
}
"""


def by_name(count: int) -> str:
    """A query for this many repositories at once, with their owners in $o0, $o1 and names in $n0, $n1."""
    inputs = ", ".join(f"$o{i}: String!, $n{i}: String!" for i in range(count))
    repos = "\n".join(f"  r{i}: repository(owner: $o{i}, name: $n{i}) {{ ...Repo }}" for i in range(count))
    return f"query({inputs}) {{\n{repos}\n}}\n{REPO}"
