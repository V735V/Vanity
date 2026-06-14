import os
from dotenv import load_dotenv

load_dotenv()

# Google Form
GOOGLE_FORM_LINK = os.getenv("GOOGLE_FORM_LINK", "")

# Moderation
MOD_LOG_CHANNEL_ID = int(os.getenv("MOD_LOG_CHANNEL_ID", "0"))

# Event Logging (falls back to the moderation log channel)
EVENT_LOG_CHANNEL_ID = int(
    os.getenv("EVENT_LOG_CHANNEL_ID", os.getenv("MOD_LOG_CHANNEL_ID", "0"))
)

# Welcome Message 
RULES_CHANNEL_ID = int(os.getenv("RULES_CHANNEL_ID", "0"))
INTRODUCE_CHANNEL_ID = int(os.getenv("INTRODUCE_CHANNEL_ID", "0"))
STUDYHELP_CHANNEL_ID = int(os.getenv("STUDYHELP_CHANNEL_ID", "0"))
CHANNELGUIDE_CHANNEL_ID= int(os.getenv("CHANNELGUIDE_CHANNEL_ID", "0"))

# Welcome Banner (optional)
WELCOME_BANNER_URL = os.getenv("WELCOME_BANNER_URL", "")
