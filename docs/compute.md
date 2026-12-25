# Where things run

| Work | Where | Notes |
|---|---|---|
| Viewing, masks, typesetting, checks, the runner, review | this machine, CPU | numpy, OpenCV, Pillow |
| Art restoration (`mt restore`) | this machine, a GPU worker, or Modal | LaMa, about 200 MB; see below |
| Drawn sound effects, the second reader, read-back | one OpenAI-compatible endpoint | `MT_IMAGE_BASE_URL`, `MT_IMAGE_API_KEY`; see [gateway.md](gateway.md) |
| The page agents | whatever agent CLI you use | [`rig/agent-commands.md`](../rig/agent-commands.md) |
| Scan cleaning (`skills/scan-clean`) | a GPU helps a great deal | optional |

## Art restoration backends

`MT_RESTORE_BACKEND` is a list tried in order: `local`, `http`, `modal`. The default is `local`.

- **local.** `pip install "torch<2.16"` (2.16 took out the function that reads the model file). Works on CPU; a restore of a large page can take a minute and several GB of
  memory. With many agents on one machine, memory is the limit: `MT_LAMA_SLOTS` (restores at a time, default 1)
  and `MT_LAMA_MAX_PX` (largest crop worked at once) bound it.
- **http.** Any machine with a GPU: your own, a rented one (RunPod, Lambda, Vast, a cloud VM), reached over a
  private network or a tunnel.

  ```bash
  # on the GPU machine
  pip install "torch<2.16" numpy pillow
  python restore_server.py --host 0.0.0.0 --port 8765 --token "$SECRET"      # it refuses any host but this machine without a token
  # where the pages are
  export MT_RESTORE_BACKEND=http,local MT_RESTORE_URL=http://gpu-host:8765 MT_RESTORE_TOKEN="$SECRET"
  python skills/manga-localize/tools/mt.py doctor
  ```

  `restore_server.py` is one file with no dependency on the rest of the toolkit. It receives only the crops under
  a mask, works in memory and writes nothing. It is plain HTTP with an optional shared token: keep it on a
  private network or behind your own TLS proxy.
- **modal.** `pip install modal`, `modal deploy skills/manga-localize/tools/lama_modal.py` once, then
  `MT_RESTORE_BACKEND=modal,local`. `MT_MODAL_CAP_USD` keeps an account's month under a figure you set.

A worker that fails is set aside for ten minutes and the next backend in the list is used. If `local` is not in
the list and nothing else answers, the restore stops with an error; it never sends crops anywhere you did not name.

In a chapter run, `[restore] backend` in `run.toml` is written to `mt-restore.json` in the run folder, and the
page tools obey that file over the environment, so a page agent cannot redirect restores.

## What leaves the machine

- To the model endpoint: crops of the page around a sound effect (image edit), and whole pages or crops for the
  second reader and read-back. Only when the agent runs those tools.
- To a restore worker or Modal: the crops under a restore mask, if you chose that backend.
- To the agent's own provider: whatever the agent looks at, which is the pages.

Nothing else. No telemetry, no update check. Models are downloaded once from the URLs in `THIRD_PARTY.md`.
