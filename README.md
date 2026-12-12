# Telegram upload bot action

Reusable Docker GitHub Action that sends CI or release information and local
files to Telegram. It builds the official [Telegram Bot API server](https://github.com/tdlib/telegram-bot-api)
and runs it in `--local` mode so files can be uploaded as documents up to
**2,000,000,000 bytes per file**.

The Python application uses [pyTelegramBotAPI](https://github.com/eternnoir/pyTelegramBotAPI)
for Telegram requests and [Rich](https://github.com/Textualize/rich) for logs and
progress. It sends an HTML-formatted summary, then uploads each selected file in
order, preserving its filename. An empty `path` sends only the summary.

## Inputs

| Input | Required | Default | Description |
| --- | --- | --- | --- |
| `bot-token` | Yes | — | Telegram bot token, usually from `secrets` |
| `chat-id` | Yes | — | Telegram chat ID or channel username, such as `@my_channel` |
| `api-id` | Yes | — | Telegram application API ID from [my.telegram.org](https://my.telegram.org) |
| `api-hash` | Yes | — | Telegram application API hash from [my.telegram.org](https://my.telegram.org) |
| `is-release` | No | `false` | Send release information instead of CI information |
| `path` | No | Empty | Workspace files, directories or glob patterns, separated by newlines or commas |
| `tags` | No | Empty | Custom tags, separated by newlines or commas; a leading `#` is optional |
| `log-out` | No | `false` | Call the cloud Bot API `logOut` before starting the local server when migrating from the cloud |
| `api-startup-timeout` | No | `120` | Seconds to wait for the local Bot API server to become ready |
| `upload-timeout` | No | `1800` | Timeout in seconds for each document upload |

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

Use a **Linux runner**, such as `ubuntu-latest`. GitHub Docker container actions
are not supported on Windows or macOS runners.

Create these repository secrets in **Settings → Secrets and variables → Actions**:

- `TELEGRAM_BOT_TOKEN`: bot token from [@BotFather](https://t.me/BotFather).
- `TELEGRAM_CHAT_ID`: target chat ID or channel username, such as `@my_channel`.
- `TELEGRAM_API_ID`: application `api_id` from [my.telegram.org](https://my.telegram.org).
- `TELEGRAM_API_HASH`: application `api_hash` from [my.telegram.org](https://my.telegram.org).

Sign in to [my.telegram.org](https://my.telegram.org), open **API development
tools**, and register an application to obtain the API ID and hash. These are
application credentials, separate from the bot token; see Telegram's
[API ID instructions](https://core.telegram.org/api/obtaining_api_id).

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
        uses: Tools-cx-app/telegram-upload-bot@master
        with:
          bot-token: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          chat-id: ${{ secrets.TELEGRAM_CHAT_ID }}
          api-id: ${{ secrets.TELEGRAM_API_ID }}
          api-hash: ${{ secrets.TELEGRAM_API_HASH }}
          path: dist/*.zip
          tags: preview
          # Enable only for the initial cloud-to-local migration:
          # log-out: "true"
```

The HTML summary includes commit information, custom tags, and a link to the
workflow run. The selected files follow as separate Telegram documents.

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
        uses: Tools-cx-app/telegram-upload-bot@master
        with:
          bot-token: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          chat-id: ${{ secrets.TELEGRAM_CHAT_ID }}
          api-id: ${{ secrets.TELEGRAM_API_ID }}
          api-hash: ${{ secrets.TELEGRAM_API_HASH }}
          is-release: "true"
          path: dist/*.zip
          tags: stable
```

If the release job has already built the files, pass those output paths directly
and omit the download step. Leave `path` empty for a summary-only release
notification.

## Run locally with Docker

Build the image and mount the directory containing the files. Set credentials in
your shell environment before running the container:

```bash
docker build --build-arg CMAKE_BUILD_PARALLEL_LEVEL=2 -t telegram-upload-bot .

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
  telegram-upload-bot
```

Add `-e LOG_OUT=true` only for the initial cloud-to-local migration. The optional
environment variables match the action inputs: `IS_RELEASE`, `TAGS`, `LOG_OUT`,
`API_STARTUP_TIMEOUT`, and `UPLOAD_TIMEOUT`. `UPLOAD_PATH` corresponds to `path`.
Set `UPLOAD_PATH` to an empty string to send only the summary.

## Development checks

Install the Python package and run the unit tests locally:

```bash
python -m pip install .
python -m unittest discover -s tests -v
```

After building the image, check the compiled server and installed package without
Telegram credentials:

```bash
docker run --rm --entrypoint telegram-bot-api telegram-upload-bot --version
docker run --rm --workdir /tmp --entrypoint python telegram-upload-bot \
  -c "import bot, telebot, rich; print('imports OK')"
```

## Build and runtime notes

- The multi-stage Dockerfile compiles Bot API **10.5**, pinned to upstream commit
  [`5df614c91dab8662cfbb24a501ec89949fdcfebb`](https://github.com/tdlib/telegram-bot-api/commit/5df614c91dab8662cfbb24a501ec89949fdcfebb),
  with its recursive TDLib submodules. The builder uses Debian bookworm, CMake
  Release, g++, OpenSSL, zlib, and gperf. The runtime is `python:3.12-slim-bookworm`
  with the installed Python package and compiled `telegram-bot-api` binary.
- A cold TDLib build can take tens of minutes and substantial memory. It happens
  before the action starts, so increasing `api-startup-timeout` does not extend
  Docker's compilation time. The default compile parallelism is **2**; use
  `--build-arg CMAKE_BUILD_PARALLEL_LEVEL=1` on a memory-constrained local builder,
  or increase it on a larger builder. GitHub builds the Docker action from its
  Dockerfile; do not assume the validation workflow's cache is shared with every
  consuming workflow.
- The Python entry point supervises the local server on `127.0.0.1:8081`, waits
  for readiness, and stops it on success or failure. It passes local file URIs to
  `send_document` so the API server reads files from the same container. No port
  publishing or separate server process is needed in the calling workflow.
- File matching and validation errors fail before sending a notification. A later
  Telegram or network failure also fails the action; summaries and files already
  sent remain in the chat. Uploads are sequential.
- Commit metadata comes from the workflow's event payload or local Git history.
  Standard `GITHUB_*` environment variables are supplied by GitHub Actions.
- The test workflow runs Python 3.12 unit tests, builds the Docker image with a
  GitHub Actions layer cache, and checks the server binary and Python imports
  without credentials. It does not send Telegram messages.
