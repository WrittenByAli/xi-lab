---
title: XI-Lab Selection Room
emoji: 🏏
colorFrom: green
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
license: other
short_description: Pick a cricket XI with agents that simulate the match
---

# XI-Lab Selection Room

XI-Lab is a cricket XI selection engine. It simulates matches ball by ball with
models trained on [Cricsheet](https://cricsheet.org) data (ODC-BY licence).

This Space runs the whole product in one container:

| Path | What it is |
|---|---|
| `/` | The Selection Room, an open agentic website. Two agents run in your browser on your own model key: **selector** picks the XI and **challenger** argues for a player left out and tests the swap by simulation. |
| `/app/` | The XI-Lab web app: XI builder, match simulator, players, compare, results. |
| `/api/` | The XI-Lab API (for example `/api/health`, `/api/ready`). |

The agents' messages, and the page data they read, go to the LLM provider you
choose. Your key stays in your browser's storage for this site.

Limits: men's T20 is the only format with a trained ball model. There are no
live scores, injuries or weather. The win chance is a simulation estimate and
back-tests are often close to a coin flip. This is not betting advice.

Published XIs go to a public log with no delete route. Space storage is
temporary, so the log resets when the Space restarts or rebuilds.

Source: https://github.com/WrittenByAli/xi-lab
