# ECS private trial

Based on `creative-agent` (5.9.0-beta.2), including the latest Key-settings UI.
This is not a public-production or OSS deployment. No local secrets or task data
are included in the upload. The original OpenClaw installation is left intact.

Layout:

- `/opt/lgypainter/releases/<release>`: read-only application source
- `/opt/lgypainter/current`: symlink to active release
- `/opt/lgypainter/venv`: dedicated Python environment
- `/var/lib/lgypainter`: database, uploads/settings, generated media
- `/etc/lgypainter/environment`: service configuration, root-owned, mode 0600
- `lgypainter.service`: one application process with bounded concurrency

Create a non-login `lgypainter` system user. Create the data subdirectories
`generated_images`, `generated_videos`, and `runtime_uploads`, owned by that user.
Link the two generated-media directories into the application release, and link
`current` to that release. Install dependencies into the dedicated venv and copy
the service and initial environment templates to the locations above.

Start with `systemctl enable --now lgypainter.service`. Verify service state,
HTTP responses for `/`, `/api/config`, and both creative-agent static assets;
then verify rendering and missing-Key behavior. Do not run paid generation tests
without explicit approval. Do not print secrets or include them in command lines.

The service listens only on `127.0.0.1:9527`. Before exposing any port, arrange
HTTPS and authentication, protect generated-media routes as well as APIs, and
obtain approval for the exact public-access change. Configure credentials through
a secure user-operated step. Never transfer the workstation `.env` implicitly.

This trial retains local-media storage. OSS migration, disk-budget enforcement,
and automatic retention remain future work. Do not use it for unattended bulk
generation before storage monitoring and retention are in place.

Rollback: stop `lgypainter.service`; no need to remove the release or database.
After inspecting that no tasks are active, a previous release can be selected by
changing `current` and restarting the service. Never run several Uvicorn workers:
the current embedded scheduler must have a single owning process.

## Trial verification (2026-10-24)

- Active release: `/opt/lgypainter/releases/20261024-beta2`, version
  `5.9.0-beta.2`; isolated deployment work is on `codex/ecs-trial`.
- Uploaded archive SHA-256:
  `33ca04ede473440d94413be7970cf231854e85c6e7498bd0a8ff9c537de4f66c`.
- Systemd reports enabled, active/running, with zero automatic restarts at
  verification. Listening socket is `127.0.0.1:9527` only.
- Root HTML, both main and assistant CSS/JS, logo, `/api/status`, and
  `/api/batches` returned HTTP 200 with appropriate content types.
- `/api/config` reports the expected version; `/api/agent/config` reports
  DeepSeek as unconfigured. No workstation secrets were uploaded and no paid
  model requests were submitted.
- Environment and database are mode 0600; persistent data directory is 0700.
  The application runs as the non-login `lgypainter` user, not root.
- OpenClaw gateway remained inactive. Its existing installation was not deleted.
- `meowhui.cn` was supplied for a future public deployment; no DNS, public
  ingress, or TLS configuration was changed in this private trial.
- Browser rendering through a private connection and real DeepSeek/generation
  calls remain unverified. Public access, credentials, OSS, storage retention,
  and bulk-load validation are not completed by these HTTP checks.

Local regression suite before packaging: 69 tests passed. The archive includes
the deployment templates but predates this verification note.
