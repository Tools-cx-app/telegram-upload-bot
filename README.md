# Telegram upload bot action

Reusable Docker GitHub Action that sends CI or release information and local
files to Telegram. It pulls a prebuilt image from GitHub Container Registry with
an already compiled official [Telegram Bot API server](https://github.com/tdlib/telegram-bot-api),
built from the upstream `master` branch when the image is published, and runs it
in `--local` mode so files can be uploaded as documents up to
**2,000,000,000 bytes per file**. Upload jobs only pull and start the image;
they do not compile TDLib or install Python dependencies.

The Python application uses [pyTelegramBotAPI](https://github.com/eternnoir/pyTelegramBotAPI)
for Telegram requests and [Rich](https://github.com/Textualize/rich) for logs and
logging. It sends a native Telegram Rich Message using `sendRichMessage`, with
formatted summary blocks and the selected files embedded as document blocks in
the same message, preserving their order and filenames. An empty `path` sends
only the rich summary. This requires a Bot API server supporting
`sendRichMessage` and document rich blocks; rebuild the action image to include
the new Python code and a current upstream Bot API server.

Messages are composed directly with pyTelegramBotAPI's `InputRichMessage` and
rich block types. Attachments appear after the repository link in CI messages
and after the title in release messages. When the total file count is greater
than `fold-threshold` (default 4), a closed details block labeled `Files (N)`
contains the documents. Exactly 4 files remain expanded with the default.
File names are displayed by the document blocks without a duplicate text list.

## Inputs

| Input | Required | Default | Description |
| --- | --- | --- | --- |
| `bot-token` | Yes | — | Telegram bot token, usually from `secrets` |
| `chat-id` | Yes | — | Telegram chat ID or channel username, such as `@my_channel` |
| `topic_id` | No | Empty | Positive integer identifying a forum topic in `chat-id`. Use the `message_thread_id` from a message in that topic. |
| `api-id` | No | `21724` | Telegram application API ID from [my.telegram.org](https://my.telegram.org); override the default when needed |
| `api-hash` | No | `3e0cb5efcd52300aec5994fdfc5bdc16` | Telegram application API hash from [my.telegram.org](https://my.telegram.org); override the default when needed |
| `is-release` | No | `false` | Send release information instead of CI information |
| `path` | No | Empty | Workspace files, directories or glob patterns, separated by newlines or commas |
| `tags` | No | Empty | Custom tags, separated by newlines or commas; a leading `#` is optional |
| `fold-threshold` | No | `4` | Collapse attachments when the total file count exceeds this number; `0` collapses any nonempty set |
| `log-out` | No | `false` | Call the cloud Bot API `logOut` before starting the local server when migrating from the cloud |
| `api-startup-timeout` | No | `120` | Seconds to wait for the local Bot API server to become ready |
| `upload-timeout` | No | `1800` | Read timeout in seconds for the rich message request |

Use `path` for the files produced or downloaded by earlier workflow steps.
Relative paths resolve against `GITHUB_WORKSPACE`. Directories are traversed
recursively; glob patterns support `*`, `?`, character sets such as `[abc]`, and
`**` for recursive matching. Quote patterns in YAML, especially when they begin
with `*`.

```yaml
path: |
  dist/*.zip
  output/linux/
  reports/**/*.txt
```

Comma-separated entries are also supported:

```yaml
path: dist/linux.zip, dist/windows.zip
```

Files follow the supplied path/pattern order, with matches sorted by path; files
matched more than once are uploaded only once. Each entry must match at least one
file. All paths and sizes are checked before the summary is sent. Empty files
are rejected because Telegram cannot send them as documents. Files larger than
2,000,000,000 bytes fail the step; split or compress them in an earlier step.
Directories are not archived automatically, and existing archives are uploaded
without extraction.

The action reads files already present in the workspace. It does not download
GitHub Actions artifacts or release assets. If a file lives in another job or an
existing release, download it in the calling workflow before running this action.
The previous `artifact-names`, `files`, and `github-token` inputs are replaced by
`path`; no GitHub token is needed to upload workspace files.

## Setup

Use a **Linux x64 runner**, such as `ubuntu-latest`. The published image targets
`linux/amd64`; GitHub Docker container actions are not supported on Windows or
macOS runners. The image must be published and publicly pullable before using
this action; see [Publishing the action image](#publishing-the-action-image).

Create these repository secrets in **Settings → Secrets and variables → Actions**:

- `TELEGRAM_BOT_TOKEN`: **required**, bot token from [@BotFather](https://t.me/BotFather).
- `TELEGRAM_CHAT_ID`: **required**, target chat ID or channel username, such as `@my_channel`.
- `TELEGRAM_API_ID`: optional application `api_id` override from [my.telegram.org](https://my.telegram.org); defaults to `21724`.
- `TELEGRAM_API_HASH`: optional application `api_hash` override from [my.telegram.org](https://my.telegram.org); defaults to `3e0cb5efcd52300aec5994fdfc5bdc16`.

The action includes default application credentials (`21724` and
`3e0cb5efcd52300aec5994fdfc5bdc16`). To use a different application, sign in to
[my.telegram.org](https://my.telegram.org), open **API development tools**, and
register an application, then set the optional `TELEGRAM_API_ID` and
`TELEGRAM_API_HASH` secrets. These are application credentials, separate from the
bot token; see Telegram's [API ID instructions](https://core.telegram.org/api/obtaining_api_id).

Omit `api-id` and `api-hash` to use the action defaults. The examples leave these
inputs commented out; uncomment both after configuring your own secrets. An
explicit input referencing an unset secret is empty and overrides the default.

The bot must have permission to send messages and documents to the target chat.
Add it as an administrator with posting permission when sending to a channel.
Give the workflow `contents: read` for checkout and commit metadata. Additional
permissions, such as `actions: read` for downloading another job's artifacts,
belong to the caller's download steps.

### Moving from the cloud Bot API

When first moving a bot from `api.telegram.org` to the local server, set
`log-out: "true"` for that migration run. This calls the cloud
[`logOut`](https://core.telegram.org/bots/api#logout) method before starting the
local server. After a successful cloud logout, the bot can use the local server
immediately but **cannot return to the cloud Bot API for 10 minutes**.

Keep the default `log-out: "false"` for subsequent runs. The action does not
force a cloud logout by default, because the bot might already be using a local
server. This setting does not migrate or stop an existing local server. On exit,
the action attempts to call `logOut` on its own local server to release the
ephemeral bot session before stopping the process; this cleanup is separate from
the optional cloud logout.

Use a dedicated notification bot and avoid using the same bot concurrently in
another action, application, or Bot API server. Add workflow concurrency if
multiple runs can send with the same token. Each action invocation starts a new
local server and discards its data on exit: server identity and Telegram session
state are **not persisted across ephemeral runners**. Repeated runs are therefore
not a persistent local Bot API deployment, and reliable update delivery or a
seamless migration between local servers is not guaranteed. A bot that also
receives commands or updates should use a persistent server and state storage
instead. See upstream guidance on [moving between local servers](https://github.com/tdlib/telegram-bot-api#moving).

## CI notification with local files

Build the files before running the action. Files from the same job can be uploaded
directly; no `actions/upload-artifact` step is needed.

```yaml
name: Build and notify

on:
  push:
    branches: [main]

permissions:
  contents: read

# Use the same group in other workflows that share this bot token.
concurrency:
  group: telegram-notification-bot
  cancel-in-progress: false

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Build an example package
        run: |
          mkdir -p dist
          git archive --format=zip --output=dist/source.zip HEAD

      - name: Send CI notification and files
        uses: Tools-cx-app/telegram-upload-bot@v0.3.0
        with:
          bot-token: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          chat-id: ${{ secrets.TELEGRAM_CHAT_ID }}
          # topic_id: "42"  # Send the summary and files to this forum topic.
          # Optional: override the built-in application credentials.
          # api-id: ${{ secrets.TELEGRAM_API_ID }}
          # api-hash: ${{ secrets.TELEGRAM_API_HASH }}
          path: dist/*.zip
          tags: preview
          # Enable only for the initial cloud-to-local migration:
          # log-out: "true"
```

The rich summary includes commit information, custom tags, and a link to the
workflow run. Selected files are embedded in that same Rich Message as document
blocks; they are not sent as separate messages or concatenated into an archive.

For files produced by another job, make the notification job depend on it with
`needs` and use `actions/download-artifact` to place the files in the workspace
before passing their paths to this action.

## Release notification

Set `is-release` to `true` to send release information. The action uses release
event metadata, a tag ref, or local Git tags from the checkout. It still uploads
the workspace files selected by `path`; it does not fetch assets from the release.

This example explicitly downloads the release assets in the calling workflow:

```yaml
name: Notify release

on:
  release:
    types: [published]

permissions:
  contents: read

concurrency:
  group: telegram-notification-bot
  cancel-in-progress: false

jobs:
  notify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Download published release assets
        env:
          GH_TOKEN: ${{ github.token }}
          RELEASE_TAG: ${{ github.event.release.tag_name }}
        run: gh release download "$RELEASE_TAG" --repo "$GITHUB_REPOSITORY" --dir dist --pattern '*.zip'

      - name: Send release notification and files
        uses: Tools-cx-app/telegram-upload-bot@v0.3.0
        with:
          bot-token: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          chat-id: ${{ secrets.TELEGRAM_CHAT_ID }}
          # topic_id: "42"
          # Optional: override the built-in application credentials.
          # api-id: ${{ secrets.TELEGRAM_API_ID }}
          # api-hash: ${{ secrets.TELEGRAM_API_HASH }}
          is-release: "true"
          path: dist/*.zip
          tags: stable
```

If the release job has already built the files, pass those output paths directly
and omit the download step. Leave `path` empty for a summary-only release
notification.

## Publishing the action image

`action.yml` uses `docker://ghcr.io/tools-cx-app/telegram-upload-bot:v0.3.0`.
The image contains both the compiled Bot API server and the installed Python
application. The Dockerfile checks out upstream `master` when the builder stage
runs. A new image build can include newer Bot API and TDLib changes; a cached
builder stage reuses the previously compiled revision. To force an upstream
refresh, rebuild that stage without cache as described below. The published
`v0.3.0` image changes only when it is rebuilt and pushed; upload jobs only pull
that prebuilt image. Python source changes also require publishing an updated
image; use a new project version and action image tag for a new release.

To bootstrap the current version:

1. Push the image publishing workflow to the repository's default branch so its
   **Run workflow** button becomes available in GitHub Actions. The manual run
   can then select the branch containing these changes.
2. Run **Publish action image**. It tests Python, builds with a GitHub Actions
   layer cache, checks the compiled binary and installed package, then pushes
   `v0.3.0` and a `sha-<commit>` image tag to GHCR. That SHA identifies this
   action repository's commit, not the upstream Bot API revision. The workflow's
   `GITHUB_TOKEN` has `packages: write`; no separate registry secret is needed.
3. In the GHCR package settings, set package visibility to **Public** and verify
   `docker pull ghcr.io/tools-cx-app/telegram-upload-bot:v0.3.0` works without login.
   New packages can be private even when the source repository is public.
4. Publish/use the matching Git tag `v0.3.0`. Pushing a `v*` tag also triggers the
   publishing workflow. When triggered by a tag, wait for publishing to succeed
   before consuming that action version.

For later releases, bump the version in `pyproject.toml`, update the image tag in
`action.yml`, and refresh `poetry.lock`. Then publish the matching Git tag. The
workflow checks that the repository, project version, Git tag (when present),
and action image reference agree before compiling. When forking, also change
`action.yml` to use your lowercase `ghcr.io/<owner>/<repository>` image name.
For a fixed version, keep the action Git tag and versioned image unchanged;
use a new version for code updates.

A missing or private image makes the upload action fail to pull; it does not
fall back to compiling from source. Compilation is limited to image publishing,
Docker validation, or an explicit local source build.

## Run locally with Docker

Pull the published image and mount the directory containing the files. Set
`BOT_TOKEN`, `CHAT_ID`, `TELEGRAM_API_ID`, and `TELEGRAM_API_HASH` in your shell
environment before running the container. The default API credentials are supplied
by `action.yml`, so direct Docker or Python execution must provide them explicitly
(either the same values listed above or your own application credentials):

```bash
docker pull ghcr.io/tools-cx-app/telegram-upload-bot:v0.3.0

docker run --rm \
  -e BOT_TOKEN \
  -e CHAT_ID \
  -e TELEGRAM_API_ID \
  -e TELEGRAM_API_HASH \
  -e GITHUB_REPOSITORY=owner/repository \
  -e GITHUB_WORKSPACE=/workspace \
  -e UPLOAD_PATH='dist/*.zip,reports/' \
  -e TAGS=local \
  -v "$PWD:/workspace:ro" \
  ghcr.io/tools-cx-app/telegram-upload-bot:v0.3.0
```

Add `-e TOPIC_ID=42` to send the summary and any files to forum topic 42.
Add `-e LOG_OUT=true` only for the initial cloud-to-local migration. The optional
environment variables match the action inputs: `IS_RELEASE`, `TAGS`, `LOG_OUT`,
`API_STARTUP_TIMEOUT`, `FOLD_THRESHOLD`, and `UPLOAD_TIMEOUT`. `UPLOAD_PATH` corresponds to `path`.
Set `UPLOAD_PATH` to an empty string to send only the summary.

## Development checks

Install the Python package with its test dependencies and run the unit tests locally:

```bash
python -m pip install '.[test]'
python -m unittest discover -s tests -v
```

For a source build, compile the image explicitly (the first build can be slow):

```bash
docker build --build-arg CMAKE_BUILD_PARALLEL_LEVEL=2 -t telegram-upload-bot .
```

Then check the compiled server and installed package without Telegram credentials:

```bash
docker run --rm --entrypoint telegram-bot-api telegram-upload-bot --version
docker run --rm --workdir /tmp --entrypoint python telegram-upload-bot \
  -c "import bot, telebot, rich; print('imports OK')"
```

## Build and runtime notes

- The multi-stage Dockerfile checks out upstream `master` and compiles Bot API
  with its recursive TDLib submodules when the builder stage runs. There is no
  fixed Bot API version or commit; the revision depends on the build time and
  whether an existing builder layer is reused. The builder uses Debian bookworm,
  CMake Release, g++, OpenSSL, zlib, and gperf. The runtime is
  `python:3.12-slim-bookworm` with the installed Python package and compiled
  `telegram-bot-api` binary.
- A cold TDLib build can take tens of minutes and substantial memory. It runs
  during image publishing, Docker validation, or an explicit source build.
  Upload jobs pull the prebuilt image directly; no CMake or dependency installation
  runs in the upload path. Hosted runners can still spend time downloading the
  image and starting the local Bot API server. Increasing `api-startup-timeout`
  only changes the runtime readiness wait.
- Image builds share a GitHub Actions cache (`mode=max` includes builder layers),
  so Python-only changes can reuse the compiled TDLib stage when a cache is
  available. Docker does not invalidate the `git clone` layer just because
  upstream `master` changed. To refresh it locally, run
  `docker buildx build --load --no-cache-filter telegram-bot-api-builder -t telegram-upload-bot .`.
  To force a refresh in the publishing workflow, set the Build action's
  `no-cache-filters: telegram-bot-api-builder` option for that build.
  The default compile parallelism is **2**; use
  `--build-arg CMAKE_BUILD_PARALLEL_LEVEL=1` for a memory-constrained local builder,
  or increase it on a larger builder.
- The Python entry point supervises the local server on `127.0.0.1:8081`, waits
  for readiness, and stops it on success or failure. It passes local file URIs in
  Rich Message document blocks so the API server reads files from the same container. No port
  publishing or separate server process is needed in the calling workflow.
- File matching and validation errors fail before sending a notification. A later
  Telegram or network failure also fails the action; the action does not retry ambiguous network failures, avoiding duplicate
  messages. The summary and documents use one `sendRichMessage` request.
- Commit metadata comes from the workflow's event payload or local Git history.
  GitHub Actions automatically passes standard `GITHUB_*` environment variables
  into the container. Python reads `GITHUB_RUN_NUMBER` and `GITHUB_RUN_ID`
  directly, with legacy `RUN_NO` and `RUN_ID` as fallbacks. Docker Action
  `runs.env` expressions only expose the `inputs` context; do not add
  `${{ github.* }}` mappings there. `GITHUB_SERVER_URL`, workspace, and event
  metadata are inherited from the runner as well.
- The test workflow runs Python 3.12 unit tests, builds the Docker image with a
  GitHub Actions layer cache, and checks the server binary and Python imports
  without credentials. It does not send Telegram messages.
