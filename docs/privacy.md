---
title: Privacy policy
---

# Privacy policy

**Agent T-Mobile Bill Analyzer** · Effective date: November 29, 2026

This policy explains what information the Agent T-Mobile Bill Analyzer ("the app") uses,
why, and where it goes. The app is a personal, non-commercial project.

## Information from Google sign-in

If you choose **Sign in with Google**, the app receives your **name**, **email address**
and whether Google has verified that email address. The app asks Google only for the basic
`openid`, `email` and `profile` scopes.

The app uses this information only to:

- show a welcome message with your name, and
- check whether your email address is on the app's members list, which decides whether you
  get member or guest access.

The app does not store your Google information in a database. A signed login cookie keeps
you signed in until you log out or the cookie expires (up to 30 days).

The app's use of information received from Google APIs adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements.

## Bill information

- **Bill PDF.** The PDF you upload is processed in memory. Its text is sent to the large
  language model (LLM) provider selected in the app (Groq by default; Google Gemini,
  OpenRouter or Anthropic if chosen, or a local Ollama model that doesn't leave your computer)
  to read the bill summary table. These providers handle the data under their own privacy
  policies.
- **AI assistant (members only).** Questions you ask, together with the bill table, the
  per-person split, saved monthly totals and, if enabled, the text of the bill PDF, are sent
  to Groq to answer them. The PDF text can include the account number, address and phone
  numbers.
- **Billing config.** A billing config you upload or create in the app (names, phone
  numbers, email addresses) is kept only for your browser session.
- **Bill history (members only).** When a member clicks *Save to history*, the bill month,
  total, and per-line phone numbers and amounts are saved in the app's database. Members can
  delete a saved month at any time. Guests' data is never saved.
- **Email (members only).** When a member sends the split by email, it is sent from the
  member's own Gmail account to the addresses in the billing config. The Gmail address and
  app password typed in for this are used for that session only and are not stored.
- **API keys.** An API key you type into the app is used for your session only and is not
  stored.

## What the app doesn't do

- It doesn't sell, rent or share your information for advertising.
- It doesn't use your information for any purpose other than the features described above.
- It doesn't add its own analytics or tracking.

## Hosting

The app is hosted on Streamlit Community Cloud, which processes web requests under its own
privacy policy.

## Your choices

- **Log out** (or **Exit guest mode**) clears the bill, config and chat data from your
  session.
- You can remove the app's access to your Google account at
  [myaccount.google.com/permissions](https://myaccount.google.com/permissions).
- You can use the app as a guest without signing in with Google.

## Children

The app is not directed at children under 13.

## Changes

If this policy changes, the new version will be posted on this page with a new effective
date.

## Contact

Questions about this policy:
[open an issue on GitHub](https://github.com/dgupt6/agentTmobileBillApp/issues).
