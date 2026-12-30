"""API keys must never reach the server logs (stdout)."""
from unittest.mock import patch

from app.services import router_service

KEY = "sk-live-abcdefghijklmnop-9876"


def test_router_does_not_print_the_api_key(capsys):
    service = router_service.RouterService.__new__(router_service.RouterService)
    # Stops at the first step after the inputs are logged.
    with patch.object(router_service, "resolve_query_placeholders", side_effect=RuntimeError("stop")):
        try:
            service.get_smart_response("How many loans?", model_name="api://gpt-4o", custom_key=KEY)
        except Exception:
            pass
    output = capsys.readouterr().out
    assert "custom_key supplied: True" in output
    assert KEY not in output and KEY[:7] not in output and KEY[-4:] not in output
