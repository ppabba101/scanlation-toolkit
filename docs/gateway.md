# One endpoint for the paid calls, and running them on a subscription

Three page tools call a model: `mt edit` (the image model that redraws a sound effect), `mt secondread` and
`mt readback` (a vision model that reads the finished page). They all go to **one OpenAI-compatible endpoint**:

```bash
# .env in the repository, the run folder, or any folder above the pages (the nearest one wins)
MT_IMAGE_BASE_URL=https://api.openai.com/v1
MT_IMAGE_API_KEY=sk-...
MT_IMAGE_MODEL=<an image-editing model the endpoint lists>     # optional: mt doctor shows the default
MT_READ_MODEL=<a vision model, ideally from another family than your page agent>
```

`LLM_BASE_URL` / `LLM_API_KEY` and `OPENAI_BASE_URL` / `OPENAI_API_KEY` are accepted as well. The endpoint must
serve `POST /v1/images/edits` (multipart, with `image`, `mask`, `quality`) and `POST /v1/chat/completions` with
image input. `python skills/manga-localize/tools/mt.py doctor` lists the endpoint's models and says whether the
two it needs are there. Every call is logged to `image-calls.jsonl` with its receipt. A reader call that was
sent and got no answer (a timeout, a dropped connection) is logged as well, marked `"answered": false`, because
it may have been charged; the tools make up to four attempts and wait a little longer before each new one. An
attempt the endpoint refused, or that never reached it, is not logged.

`mt secondread --translation` (see [review.md](review.md)) is one more reader call a page, switched on by the
operator. It is only worth its cost when `MT_READ_MODEL` is from another model family than the agent that
translated.

**With only a Claude Code login and no endpoint**, let the readers go through the `claude` command:

```bash
MT_READ_MODEL=claude:claude-opus-5-6:low      # claude:MODEL:EFFORT, in the same .env
```

Everything then works except redrawing sound effects with an image model, so choose `[series] mode = "notes"` or
`"dialogue"`. Page checks at low effort read 168 of 172 Japanese lines the same as GPT-6.2 Sol did, and cost about
$0.15 a page and look at list price, against $0.08. At most `MT_CLAUDE_READERS` (14) run at a time.

A metered API key works with nothing else to set up. The rest of this page is for running those calls on a
subscription instead.

## CLIProxyAPI

[CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) is a small server that signs in to the subscriptions
you already pay for (ChatGPT/Codex, Claude, Gemini) and serves them as one OpenAI-compatible endpoint with a key
you choose. Pointed at it, the page tools' calls draw on a subscription's allowance instead of a metered key.

Before you do this, read your providers' terms: whether a subscription may be used through a proxy like this is
their decision, not this project's, and it can change. Use your own accounts only.

1. **Install and sign in**, on the machine that will run it (your own computer, or a small always-on box):

   ```bash
   git clone https://github.com/router-for-me/CLIProxyAPI && cd CLIProxyAPI
   cp config.example.yaml config.yaml
   # build or download the binary as that project's README says, then one login per subscription you have:
   ./cli-proxy-api -codex-login          # ChatGPT / Codex: text and the image models
   ./cli-proxy-api -claude-login         # Claude
   ./cli-proxy-api -login                # Google account (Gemini)
   ```

2. **Give it a client key and keep it private.** In `config.yaml`, put a long random string under
   `access: api-keys:` and set `server: host: "127.0.0.1"` if the tools run on the same machine. If it runs on
   another box, reach it over a private network (a VPN such as Tailscale or WireGuard), never the open internet:
   anyone with the address and key spends your subscriptions.

3. **Run it and point the tools at it** (the default port is 8317):

   ```bash
   ./cli-proxy-api -config config.yaml
   ```
   ```bash
   MT_IMAGE_BASE_URL=http://127.0.0.1:8317/v1
   MT_IMAGE_API_KEY=<the client key from config.yaml>
   ```
   ```bash
   python skills/manga-localize/tools/mt.py doctor --try   # "N models listed", the two models it will use, and one small picture read
   ```

### What failure looks like

These were met in practice; the page tools report the error body, so match on it.

| You see | It means | Do |
|---|---|---|
| Connection refused or a timeout | the gateway is down or the private network is not up | start it; bring the VPN up |
| An Anthropic-style 401 "Invalid authentication credentials" on Claude models only | that subscription's login on the gateway has expired; the others keep working | run `-claude-login` again on the gateway machine |
| `model_cooldown` with `reset_seconds`, or `usage_limit_reached` with `resets_at` | that subscription's allowance window is spent | wait for the reset, or use another model; this is what [scheduling.md](scheduling.md) plans around |
| 503 `auth_unavailable` for about half a minute after one failed image edit | the gateway is resting that model after an upstream error | the tools back off and retry; nothing to do |
| A model you expect is missing from `mt doctor`'s list | the gateway build is older than the model | update and restart the gateway |

Asking the image endpoint for several images in one call (`n` above 1) was silently reduced to one on the gateway
we used; the tools ask for one at a time.

## The page agents are a separate matter

The agents that do the pages run in their own command-line tools on their own sign-ins (see
[`rig/agent-commands.md`](../rig/agent-commands.md)); they do not go through this endpoint unless you choose an
agent that takes a custom endpoint (pi does). A common arrangement, and the one the long run in
[results.md](results.md) used: page agents on one subscription's CLI, the page tools' image and reader calls
through the gateway on the same or another subscription, art restoration on a GPU elsewhere.
