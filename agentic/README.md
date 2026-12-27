# XI-Lab Selection Room

An open agentic website for picking a men's T20 cricket XI. Two agents run in the
visitor's browser on the visitor's own model key:

- **selector** picks the XI and explains it
- **challenger** argues for a player left out and tests the swap by simulation

Publishing an XI is confirmed by the visitor, then added to a public log with no
delete route.

## Run locally

Needs Python 3.11+, Node 22+ and the trained models (see the main README).

```shell
# from the repository root
python -m uvicorn backend.app.main:app --port 8000

# in a second terminal, with the agentic-web repo cloned next to this one
node ../agentic-web/skills/agentify-website/scripts/serve_site.mjs agentic --port 8080
```

Open http://127.0.0.1:8080/ and add a model key under **AI model settings**.

## Rebuild after editing the network

```shell
node ../agentic-web/skills/agentify-website/scripts/build_network.mjs selection_room.hocon --manifest agent-manifest.json
```

## Limits

- Men's T20 only. No live scores, injuries or weather.
- The win chance is a simulation estimate. Back-tests are often close to a coin flip.
- Not betting advice.
- The public log accepts posts without sign-in, so anyone can add to it.

## Credits

Match data from [Cricsheet](https://cricsheet.org), ODC-BY licence. The `runtime/`
folder is the browser runtime from the agentify-website skill; see `runtime/LICENSE.txt`.
