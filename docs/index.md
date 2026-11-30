---
title: Agent T-Mobile Bill Analyzer
---

# Agent T-Mobile Bill Analyzer

A small web app that splits a T-Mobile family plan bill between the people on the plan.

## What it does

1. You upload the bill PDF.
2. An LLM agent reads the **"This bill summary"** table from the PDF, and the app checks
   that every row and the grand total add up.
3. Using a billing config (which phone line belongs to which person, and how each line is
   split), the app works out how much each person owes.
4. Members can email the split to the people on the plan, keep a monthly bill history and
   ask an AI assistant questions about the bill.

## Signing in

- **Members** sign in with Google. The app uses your name for the welcome message and your
  email address to check whether you are on the members list.
- **Guests** can use the app without signing in. Guests can run the extraction agent a few
  times per session and split the bill with their own billing config, but can't send email,
  see the bill history or use the AI assistant.

## Links

- [Privacy policy](privacy.html)
- [Source code on GitHub](https://github.com/dgupt6/agentTmobileBillApp)
- Questions or problems: [open an issue](https://github.com/dgupt6/agentTmobileBillApp/issues)

This is an independent personal project and is not affiliated with or endorsed by T-Mobile.
