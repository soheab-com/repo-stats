class GitHubError(Exception):
    """Something GitHub said no to, worded so the page can show it."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status

    @property
    def for_everything(self) -> bool:
        """Whether the next request would fail too: a bad token or a used-up rate limit."""
        return self.status in (401, 429)


class NotUsable(Exception):
    """Details of a GitHub App that can't work, worded so the page can show it."""
