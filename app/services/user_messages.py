"""
Wording shown to the user when a question can't be answered.

Every answer track uses this instead of its own "something went wrong"
text: the technical cause is printed to the server log, and the user is
told who can fix it.
"""
from typing import Optional


def contact_admin_message(source: Optional[str] = None) -> str:
    """source: friendly name of what couldn't be used, e.g. "the connected
    database" - named so the user can tell the admin what to look at."""
    where = f" from {source}" if source else ""
    return (
        f"I'm unable to answer this question{where} with the current setup. "
        "Please contact your administrator to check the relevant configuration."
    )
