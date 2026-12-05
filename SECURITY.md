# Security policy

## Supported versions

manimvox is in alpha. Security fixes go into the latest release only.

| Version | Supported |
|---|---|
| 0.1.x (latest) | Yes |
| Older | No |

## Report a vulnerability

Please report vulnerabilities privately, not in a public issue.

1. Open the [private reporting form](https://github.com/LaplacianAI/manimvox/security/advisories/new) (the repository's **Security** tab, then **Report a vulnerability**).
2. Describe the problem, the version, and the steps or input that show it.

The report is visible only to you and the maintainers. We will reply in the advisory, agree a fix and a disclosure date with you, and credit you in the advisory unless you prefer not to be named.

## What is in scope

manimvox runs on your machine and talks to the network only in a few places. Issues in these are especially welcome:

- **Downloads:** voice models, assets (`manimvox assets add`) and the `skills` installer run by `npx`. A download must ask first, unless `--yes` is given. Assets come only from public https hosts, redirects and the address actually connected to included, and `npx` fetches only from the public npm registry or the mirror set in `MANIMVOX_NPM_REGISTRY`, never one a project's `.npmrc` names.
- **Online voices:** OpenAI, ElevenLabs, Sarvam AI, Gnani.ai and edge-tts receive the narration text. A render asks before sending it, unless `--yes` or `MANIMVOX_ALLOW_ONLINE=1` is given (the agent tools need `allow_online=true`); `MANIMVOX_ASSUME_YES=1` covers downloads only. Keys are read from environment variables and sent only to those services.
- **Agent tools:** the tools in `manimvox.tools` and `manimvox.integrations` are pinned to a project folder, media files they open included; reading or writing outside it is a bug. A pinned agent that may write episodes and render can still run code as you, by design: run it in a container or VM when the model or its input is untrusted.
- **Files a project loads:** episode files are Python and run as code. Model, scan and media files are data, and must never be executed or make manimvox read other files (a playlist saved as a media file is refused, and the files a 3D model names are read only from its own folder).

Vulnerabilities in a dependency (Manim, PyAV, VTK and others) should go to that project. Tell us too if manimvox should raise its minimum version.
