Proof of concept grant application system.

Build the documentation locally with `just docs` and open `docs/_build/html/index.html`.

## Core grant suggestions

Add `compose.matching.yaml` to the deployment's Compose file list before the
release override. Place the Literenare checkout beside IT42 (the default is
`../literenare`). Set `JEV_API_KEY` in Literenare's private `.env`. Copy
`env/core-match.env.example` to `env/core-match.env` and set
`LITERENARE_API_KEYS` to a separate random key shared by Literenare and the
matching worker. Give both credential files mode 0600.

The supplied egress policy allows model requests to `10.42.0.2:11434` over
the host's `wg0`. Install `docker/matching-egress.nft` as
`/etc/it42-matching-egress.nft` and `docker/it42-matching-egress.service` in
`/etc/systemd/system/`. Run `systemctl daemon-reload` and
`systemctl enable --now it42-matching-egress` on the host. Update the policy
when changing the model endpoint.

Set `IT42_MATCH_WORKER_IMAGE` to the release image used by the web services.
Set `GRANT_MATCHING_ENABLED=0` to disable scheduling and display on Core.
Increment `GRANT_MATCHING_VERSION` after changing the model or ranking
configuration to refresh cached results on the next login or visit.
