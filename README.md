# Open HackUI
[Hack Club](https://hackclub.com)'s free Open WebUI instance, with automatic key insertion from [ai.hackclub.com](https://ai.hackclub.com)!

## how?
Non-exhaustive list of setup steps:
1. Clone the repo (duh) `git clone https://github.com/hackclub/open-hackui.git` and `cd open-hackui`
2. Run `cp .env.example .env`
3. Fill in these vars:
    - OAUTH_CLIENT_ID (get at [auth.hackclub.com](https://auth.hackclub.com), turn on the `slack_id` scope)
    - OAUTH_CLIENT_SECRET (^^)
    - WEBUI_SECRET_KEY (create with `openssl rand -hex 32`)
4. Run `docker compose up -d`

Open HackUI should be up and running on port `1927` and the proxy on port `9173`. Deploy both to a domain.

Make sure to edit these vars to their deployed urls in `.env`:
- `WEBUI_URL` (your deployed Open HackUI instance url)
- `CORS_ALLOW_ORIGIN` (same as `WEBUI_URL`, otherwise other sites can read your users' chats)
- `PROXY_URL` (your deployed proxy url)
- `EXTERNAL_PWA_MANIFEST_URL` (your proxy url + `backend/manifest.json`)

You might need to run `docker compose down && docker compose up -d` for the changes to apply!

### stupid manual steps:
1. login with your admin account (do this before you share the link, the first user becomes admin!)
2. go to the admin panel, then Functions
3. make a new function, paste in [`functions/inserther.py`](functions/inserther.py) and save it
4. turn it on
5. open its settings and pick a `MODE`:
    - `off`: only saves Slack IDs
    - `test`: gives everyone a fake key, to see if it works
    - `real`: gets a real key from [ai.hackclub.com](https://ai.hackclub.com) (doesn't work yet, needs mahad)
6. log out and back in, as everyone gets their key at login
7. add [`functions/email_guard.py`](functions/email_guard.py) the same way and turn it on. Without it, every user can look up everyone's email address

The connection to Hack Club AI, the models and a web search tool are added for you. The model list refreshes once a day, at the first login after 24 hours. In the same settings, you can change the max price of the models and which ones to hide.

## and now?
Pick a model and go chatting! In `test` mode you'll get an error, because the key is fake (it looks like `sk_test_13:07:42_...`).

You can see your key in Settings > Profile. Want to use your own? Get one from [ai.hackclub.com](https://ai.hackclub.com) and put it in `hackclub_ai_key` there.

(the slow response times are not my fault, it's Hack Club AI 🤷)

## what?
This will sound a bit cunfusing. If you don't get it, I'd love to explain it to you! Contact [me on the Slack](https://hackclub.enterprise.slack.com/team/U0A55A4B21K) or use [#open-hackui](https://hackclub.enterprise.slack.com/archives/C0B8SN92ALR).

Open WebUI has Event functions, which run inside Open WebUI when something happens. [`functions/inserther.py`](functions/inserther.py) runs when a user logs in:
1. It gets their Slack ID from Hack Club Auth and saves it. You can see it in the admin panel when you edit a user.
2. If they don't have a key yet, it gets one from ai.hackclub.com and saves it as the user variable `hackclub_ai_key`.
3. Once a day, it gets the models from ai.hackclub.com and gives them a nice name and an icon.

There is one connection to ai.hackclub.com for everyone, with the header `Bearer {{user.variables.hackclub_ai_key}}`. So Open WebUI fills in the key of the user who is chatting.

Web search is a tool that Inserther adds, called `hackclub_search`. It uses [Exa](https://exa.ai) through ai.hackclub.com, also with the key of the user who is chatting, and is on by default for every model. A search costs about $0.007 of their daily limit.

# who?
[ai.hackclub.com](https://ai.hackclub.com) exists, but there is no general UI. A lot of Hack Clubbers made some (including [me](https://github.com/MatthiasLubbertsen/HatGPT)!), but none have all features. I used Open WebUI in the past and it feels super polished. <!-- crazy scentence, update it -->

After months of DMs with @skyfallwastaken (mahad), Open HackUI was born. A free UI for Hack Clubbers, with some more convenience. 

TODO: 
- [ ] make readme from memos
- [x] webmanifest
- [ ] init
- [ ] vars to fill in .env - don't forget url