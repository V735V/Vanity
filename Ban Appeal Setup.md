# Google Form to Discord Webhook Integration

This guide explains how to automatically send Google Form submissions to a Discord channel using a webhook.

# Important Note

This is NOT part of the main Discord bot code. This is a separate Google Apps Script that runs independently in Google Sheets.

## What This Does

When someone submits a ban appeal form (or any form), this script automatically:
1. Captures the form data
2. Formats it into a nice Discord embed
3. Sends it to your specified Discord channel via webhook

## Prerequisites

- A Google Form linked to a Google Sheet
- A Discord channel where you want to receive submissions
- "Manage Webhooks" permission in that Discord channel

## Step 1: Create a Discord Webhook

1. Go to your Discord server
2. Navigate to the channel where you want form submissions
3. Click the gear icon (Channel Settings)
4. Go to **Integrations** → **Webhooks**
5. Click **New Webhook**
6. Name it (e.g., "Ban Appeal Webhook")
7. Copy the **Webhook URL** (looks like: `https://discord.com/api/webhooks/...`)
8. Click Save

## Step 2: Set Up Your Google Form & Sheet

1. Create your Google Form with these exact field names (case-sensitive):
   - "Your Discord Username?"
   - "Your Discord User ID?  " (note the spaces)
   - "Why were you banned?  "
   - "Do you believe this action was a mistake? If so, why?  "
   - "Why should we give you another chance?  "

2. Connect the form to a Google Sheet (Responses → Link to Sheets)

## Step 3: Add the Script to Google Sheets

1. Open the linked Google Sheet
2. Click **Extensions** → **Apps Script**
3. Delete any default code
4. Paste the code below
5. Replace `"_____"` with your actual Discord webhook URL
6. Click **Save** (Ctrl+S or Cmd+S)
7. Name your project (e.g., "Discord Form Webhook")

## The Code

```javascript
const DISCORD_WEBHOOK_URL = "_____"; // Replace with your actual Discord webhook URL

function onFormSubmit(e) {
  const values = e.namedValues;

  const payload = {
    "username": "Ban Appeal",
    "embeds": [{
      "title": "New Ban Appeal",
      "color": 14423100,
      "fields": [
        {
          "name": "Discord Username",
          "value": (values["Your Discord Username?"] || ["Unknown"])[0].trim(),
          "inline": false
        },
        {
          "name": "Discord User ID",
          "value": (values["Your Discord User ID?  "] || ["Unknown"])[0].trim(),
          "inline": false
        },
        {
          "name": "Why Were You Banned?",
          "value": (values["Why were you banned?  "] || ["Not provided"])[0].trim(),
          "inline": false
        },
        {
          "name": "Was This a Mistake?",
          "value": (values["Do you believe this action was a mistake? If so, why?  "] || ["Not provided"])[0].trim(),
          "inline": false
        },
        {
          "name": "Why Should We Give You Another Chance?",
          "value": (values["Why should we give you another chance?  "] || ["Not provided"])[0].trim(),
          "inline": false
        }
      ],
      "timestamp": new Date().toISOString()
    }]
  };

  const options = {
    method: "post",
    contentType: "application/json",
    payload: JSON.stringify(payload)
  };

  UrlFetchApp.fetch(DISCORD_WEBHOOK_URL, options);
}