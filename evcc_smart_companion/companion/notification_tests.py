from dataclasses import dataclass
from secrets import token_hex
from time import monotonic

from .integrations import HomeAssistant, IntegrationError, object_value
from .notifications import button, translate

TEST_WINDOW = 300
TEST_ACTION = "EVCCSC_TEST_"
CHOICES = ("a", "b")


@dataclass
class NotificationTest:
    owner: str
    expires: float
    choice: str | None = None


class NotificationTests:
    def __init__(self, ha: HomeAssistant):
        self.ha = ha
        self.tests: dict[str, NotificationTest] = {}

    async def send(self, target: str, owner: str, language: str) -> str:
        now = monotonic()
        self.tests = {
            test_id: test for test_id, test in self.tests.items() if now < test.expires + TEST_WINDOW
        }
        test_id = token_hex(16)
        self.tests[test_id] = NotificationTest(owner, now + TEST_WINDOW)
        try:
            await self.ha.notify(
                target,
                {
                    "title": translate(language, "interactive_test_title"),
                    "message": translate(language, "interactive_test_message"),
                    "data": {
                        "actions": [
                            button(
                                f"TEST_{test_id}_{choice}", translate(language, f"interactive_test_{choice}")
                            )
                            for choice in CHOICES
                        ]
                    },
                },
            )
        except IntegrationError:
            self.tests.pop(test_id, None)
            raise
        return test_id

    def status(self, test_id: str, owner: str) -> dict[str, str] | None:
        test = self.tests.get(test_id)
        if not test or test.owner != owner:
            return None
        if test.choice:
            return {"status": "answered", "choice": test.choice}
        return {"status": "waiting" if monotonic() < test.expires else "expired"}

    def answer(self, event: dict) -> bool:
        action = object_value(event.get("data")).get("action")
        if not isinstance(action, str) or not action.startswith(TEST_ACTION):
            return False
        test_id, _, choice = action.removeprefix(TEST_ACTION).partition("_")
        test = self.tests.get(test_id)
        if test and test.choice is None and choice in CHOICES and monotonic() < test.expires:
            test.choice = choice
        return True
