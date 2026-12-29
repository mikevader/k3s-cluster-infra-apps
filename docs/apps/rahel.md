# Rahel (personal assistant)

Rahel is a personal assistant on Discord. She runs on [Hermes Agent](https://github.com/NousResearch/hermes-agent)
in the [agents group](../cluster-core/app-groups.md#agents-group), namespace `rahel`, manifests in
`apps/80-agents/rahel/`. The LLM is Claude through the Anthropic API.

## What she can do

| Allowed | Blocked |
|---|---|
| chat, voice messages, memory, search in past chats, skills, to-dos, scheduled jobs, web search, reading images | shell, code, files, browser, subagents, installing MCP servers, Discord moderation |

She reads untrusted text, so a prompt injection must not find a powerful tool. The limits, from
the outside in:

1. **Group guardrails:** no access to the LAN, the cluster or the Kubernetes API; Vault only
   below `framsburg/agents/`. Two exceptions: the pod reaches Traefik for the
   [web interface](#web-interface) sign-in, and [Whisper](whisper.md) for voice messages. Her web
   tools refuse private addresses.
2. **Pinned config:** `config/hermes.yaml` is mounted as Hermes'
   [managed scope](https://hermes-agent.nousresearch.com/docs/user-guide/managed-scope). Its keys
   win over the config on the volume, and neither Rahel nor a slash command can change them.
3. **Only you:** messages from anyone not in `allowed-users` are ignored.
4. **Skills need approval:** new and changed skills wait for `/skills approve`.

She can still reach the internet, so web access remains a way to leak what is in a chat.

## Setup

### 1. Discord bot

In the [Developer Portal](https://discord.com/developers/applications), create an application of
its own for Rahel (two gateways can't share a token):

1. *Bot*: turn on **Message Content Intent** and **Server Members Intent**. Without the first,
   Discord refuses the connection.
2. *Bot* → *Reset Token*: copy the token for the next step.
3. Invite it, with the application ID in place of `APP_ID`:
   `https://discord.com/oauth2/authorize?client_id=APP_ID&scope=bot+applications.commands&permissions=309237763136`
4. In Discord, turn on *Settings → Advanced → Developer Mode*, then right-click your name →
   *Copy User ID*.

### 2. Anthropic key

Create a key only for Rahel, in a workspace of its own with a spend limit. Claude Opus 5.6 needs
30-day data retention; it isn't available to organizations with zero data retention.

### 3. Secrets

The values are read without echo and don't end up in the shell history (zsh):

```sh
P=framsburg/agents/rahel
read -rs "V?Anthropic key: "
printf %s "$V" | vault kv put -mount=secret $P/anthropic api-key=-
read -rs "V?Discord token: "
printf %s "$V" | vault kv put -mount=secret $P/discord bot-token=-
vault kv patch -mount=secret $P/discord allowed-users=<your user ID>
unset V
```

Do this before the merge, otherwise the pod waits for its Secret.

### 4. First start

```sh
kubectl -n rahel get externalsecret,pod
kubectl -n rahel logs deploy/rahel -f
```

Then send Rahel a direct message, and `/sethome` in the chat that should receive reminders. In
server channels she answers only when mentioned, except in those listed under
`free_response_channels` in `config/hermes.yaml`. Send `/sethome` there, not together with a
mention elsewhere: the mention opens a thread, and the thread becomes the home channel.

## Voice

Send a voice message where Rahel would also answer a typed one. She posts the recognized text
(🎙️), then answers in text and as a voice message. Typed messages get a text answer only.

| Command | Effect in the current chat |
|---|---|
| `/voice tts` | speaks every answer |
| `/voice off` | never speaks |
| `/voice on` | speaks only after a voice message (the default) |
| `/voice join`, `/voice leave` | conversation in the voice channel you are in |

- **Recognition** runs on the cluster's GPU, see [Whisper](whisper.md): Swiss German in, High
  German out. Check the posted text when names, dates or numbers matter.
- **Speech output** is [Piper](https://github.com/OHF-Voice/piper1-gpl), computed in Rahel's pod.
  Another voice from its [list](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/VOICES.md):
  change `tts.piper.voice` in `config/hermes.yaml`.
- The recording isn't sent to a speech service on the internet. The recognized text goes to
  Claude like a typed message.

## Web interface

<https://rahel.framsburg.ch> is the Hermes Webapp: chats, settings, skills and scheduled jobs.

!!! danger "Signing in is shell access"
    The Webapp contains a terminal in the container. Whoever signs in can read the Anthropic key
    and the Discord token, and Hermes accepts **every** account that Authentik admits. An
    application without a binding admits all users.

Set it up in Authentik before the merge (*Applications → Applications → Create with provider*):

1. **Application:** name `Rahel`, slug `rahel`.
2. **Provider:** OAuth2/OpenID.

    | Field | Value |
    |---|---|
    | Client type | Public |
    | Client ID | `rahel-webapp` |
    | Redirect URI (strict) | `https://rahel.framsburg.ch/auth/callback` |
    | Signing key | an RSA key; without one Hermes rejects the login |
    | Encryption key | none |
    | Scopes | `openid`, `profile`, `email`, `offline_access` |

3. **Bindings:** bind your own user, nothing else.

To check it: *Applications → Rahel → Check access* must fail for any other user. If the Webapp
doesn't come up, `kubectl -n rahel exec deploy/rahel -- hermes webapp --status` gives the reason.

## Operation

- **Persona and settings:** edit `config/SOUL.md` or `config/hermes.yaml`; the merge restarts the
  pod. A running chat keeps the old persona until `/new`.
- **Updates:** change tag and digest of the image. Read the release notes first and check that the
  blocked toolsets still exist under the same names.
- **Data:** memory, skills, chats and jobs are on the PVC `rahel-data` (Longhorn, daily backup).
- **Shell in the container:** `kubectl -n rahel exec -it deploy/rahel -- hermes doctor`. The
  `hermes` command switches to the right user by itself.
