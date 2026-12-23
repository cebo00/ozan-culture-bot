"""A temporary Telegram rejection that must not consume a game round."""


class PromptDeferred(Exception):
    def __init__(self, delay, reason="telegram"):
        super().__init__(reason)
        self.delay = delay
        self.reason = reason


def telegram_wait(exc):
    if exc.error_code == 429:
        try:
            # Respect Telegram's actual RetryAfter, plus a one-second guard.
            wait = max(1, int(exc.result_json.get("parameters", {}).get("retry_after", 10))) + 1
        except (TypeError, ValueError):
            wait = 11
        return PromptDeferred(wait, "rate")
    if exc.error_code >= 500:
        return PromptDeferred(10)
    if exc.error_code == 403:
        return PromptDeferred(60)
    return None
