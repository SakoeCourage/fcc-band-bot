# fcc-band-bot

The Family City Chapel band bot keeps one Telegram message pinned for the musicians and gives the director private controls. The bot uses long polling. Run only one copy per token.

## Deploy from GitHub to Dokploy

1. Create a private GitHub repository named **fcc-band-bot**. Upload the extracted source files with `Dockerfile`, `bot.py` and `setlist.json` at the repository root. Keep the dotfiles from the archive, including `.dockerignore` and `.gitignore`. Never upload your actual `.env`, `.venv` or `state.json`.
2. In Dokploy, create the project **Family City Chapel** and an **Application** named **fcc-band-bot**. Select GitHub, grant access to that repository, choose the branch containing the files (typically `main`), and set the build path to `/`.
3. Use the following settings before deploying.

| Setting | Value |
| --- | --- |
| Builder | Dockerfile |
| Docker File | `Dockerfile` |
| Docker Context Path | `.` |
| Advanced → Volumes | Volume Mount named `fcc-band-bot-data` mounted at `/data` |
| Replicas | 1 |
| Update order, if available | Stop first |
| Domain, port, HTTP health check, command override | Leave empty |

4. In the application's runtime **Environment** tab, set `BOT_TOKEN` to the token from [@BotFather](https://t.me/BotFather) and `DIRECTOR_ID` to your numeric Telegram user ID. Keep secrets out of build arguments. Leave the build-time option to create a .env file off.
5. Stop any local bot using this token. Save and deploy. If you need your ID, deploy with only `BOT_TOKEN`, DM the bot `/myid`, then set `DIRECTOR_ID` and redeploy. All controls stay locked until the ID is set.
6. Check Logs for the bot username and “online”. DM `/panel`. Add the bot to the band group with permission to send and pin messages. Send `/setup` in the group from your own account with anonymous admin mode off. Tap Sax Solo, Clear Cue, Next Song and Previous to verify the same pinned message updates. DM `/reset` and confirm before the show.

Keep the same volume across deployments. It holds `/data/state.json` with the group, pinned message ID, song and cue. Use a fresh Docker-managed volume for the first launch. The process runs as UID/GID 10001. If moving an existing show, stop the Mac bot first and transfer its state.json privately to that volume with owner 10001:10001 before starting the container.

Edit `setlist.json` in the repository and redeploy before rehearsal. Avoid deployments during a show. Reopen `/panel` after each restart. Your Mac can be off while Dokploy hosts the bot.

[Dokploy providers](https://docs.dokploy.com/docs/core/providers) · [Dockerfile build settings](https://docs.dokploy.com/docs/core/applications/build-type) · [Volumes and replicas](https://docs.dokploy.com/docs/core/applications/advanced)

## Optional Mac setup

1. Open the verified [@BotFather](https://t.me/BotFather) in Telegram. Send /newbot, choose a name and a unique username ending in bot, and copy the token. Keep it private.
2. In Terminal run `cd ~/band-bot && ./start.command`. Paste the token at the hidden prompt and press Return. Press Return again to leave the director ID blank if you need to look it up.
3. Open your new bot in Telegram. Tap Start and send /myid privately. Copy the numeric ID. While the ID is blank nobody can control the show.
4. Press Control-C in Terminal, then run `./start.command` again and enter that ID. The script saves both values in .env with owner-only permissions. To change them later, stop the bot and edit .env locally.
5. DM /panel. Add the bot to the performance group as an admin with permission to send and pin messages. From your own account, with anonymous admin mode off, send /setup in that group. Check the pin and the Live indicator on the panel. The first group is locked in. Repeating /setup there re-pins the same message.
6. Before the show tap Sax Solo, Clear Cue, Next Song and Previous. Check the same pin updates each time. Use /reset and confirm to return to Oduyefo.

## During the show

For local hosting only, keep the Mac plugged in, lid open, connected to the internet and Terminal running. The launcher uses caffeinate -i for the lifetime of the Python process to prevent idle sleep. Control-C stops it. After restarting, DM /panel for fresh buttons. Old panels are disabled.

- Private /start or /panel opens the controls. /setlist lists all songs. /reset asks for confirmation.
- Next and Previous move one song. Skip moves two places, bypassing Up Next. Repeat and End Song post cues and leave the song selected. Custom Cue accepts your next private text message of 1–100 characters. Back cancels.
- Jump to Song selects a song immediately. Sessions selects the first song of a session. Navigation clears cues. Wait 1.2 seconds between moves. There is no timer.
- The pinned text changes silently. Ask the band to open the pin and keep it on screen. Telegram needs connectivity on both ends. If disconnected, use hand signals and check the pin before resuming. The bot retries edits with the latest saved state.
- If pinning fails, check admin rights and resend /setup. If the initial send timed out, check for an unpinned copy before trying /setup again. The bot avoids automatically resending an uncertain initial post.
- Edit setlist.json while stopped. Each pair is a song name and concert key. State stores the song position, so check it after reordering. To deliberately unlink the group and start fresh, stop the process and move state.json to a backup location. /reset keeps the group linked.

## Local maintenance

Python 3.13 and dependencies are installed in this project's .venv. Run `.venv/bin/python -m unittest -v` for offline tests. To install in a fresh folder with Python 3.13, run `python3 -m venv .venv` then `.venv/bin/pip install -r requirements.txt` and copy .env.example to .env. Never share .env or state.json.

[Telegram bot creation](https://core.telegram.org/bots/tutorial#obtain-your-bot-token) · [Pin permissions](https://core.telegram.org/bots/api#pinchatmessage)
