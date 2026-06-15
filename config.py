import os
from dotenv import load_dotenv

load_dotenv()

# Optional fallbacks only apply to one declared server. Other servers must use /setup.
FALLBACK_GUILD_ID = int(os.getenv("FALLBACK_GUILD_ID", "0"))

# Google Form
GOOGLE_FORM_LINK = os.getenv("GOOGLE_FORM_LINK", "")

# Moderation
MOD_LOG_CHANNEL_ID = int(os.getenv("MOD_LOG_CHANNEL_ID", "0"))

# Event Logging (falls back to the moderation log channel)
EVENT_LOG_CHANNEL_ID = int(
    os.getenv("EVENT_LOG_CHANNEL_ID", os.getenv("MOD_LOG_CHANNEL_ID", "0"))
)

# Rules
RULES_CHANNEL_ID = int(os.getenv("RULES_CHANNEL_ID", "0"))
