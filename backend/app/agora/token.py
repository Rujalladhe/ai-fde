from ..config import get_settings
from .vendor.RtcTokenBuilder2 import RtcTokenBuilder, Role_Publisher

# Fixed UIDs inside every meeting room.
CUSTOMER_UID = 1001
AGENT_UID = 1002
SCREEN_UID = 1003
HUMAN_UID = 2001

TOKEN_TTL = 3600 * 6


def build_token(channel: str, uid: int | str) -> str:
    s = get_settings()
    return RtcTokenBuilder.build_token_with_rtm(
        s.agora_app_id, s.agora_app_certificate, channel, str(uid), Role_Publisher, TOKEN_TTL, TOKEN_TTL
    )
