# J.U.L.Y — a personal AI assistant

July is a voice-first personal assistant that runs on your own laptop. She lives in a sci-fi HUD, listens for her name, talks back, and actually *does* things: reads your email and calendar, checks your coursework, researches the web, opens apps and sites, plays music and saves files.

Built by [@Somadularavikumar](https://github.com/Somadularavikumar).

> **Free to run.** The brain is Google Gemini's free tier. Every integration is optional: add only what you want.

## Features

| | |
|---|---|
| 🧠 **Brain** | Google Gemini (free tier). Falls back across several models automatically when one is busy or out of quota. Claude is supported too. |
| 🗣️ **Voice** | Always listening for "July, …". Talks back with a natural voice (Edge "Emma"). 8-second follow-up window, so you don't repeat her name. |
| 🛸 **Deep Scan hologram** | July is a 3D alien head projected as an amber scan hologram: a laser sheet sweeps through her, new emails fly in as comets, finished tasks burst in green, callouts show her workload and status, she looks up and glitches while thinking and her eyes pulse as she talks. She follows your mouse, hand or face; drag to turn her head (double-click resets). Full-screen and uncluttered: weather, agenda, coursework, tasks and the rest live in two slim side rails (badges show counts); hover, click or pinch an icon to slide its panel out, and asking July about a topic opens it by itself. |
| 📧 **Gmail + 📅 Calendar** | Search, read, draft. Sending email and creating events always need your approval. |
| 🎓 **Canvas LMS** | Upcoming assignments (submitted or not), grades, announcements. Read-only. |
| 🔍 **Research** | Searches the web, reads the top pages in parallel and answers with sources. |
| 🌐 **Do things** | Open websites and an allow-list of apps, play music on YouTube, save code and files to `Documents\July`. |
| 📷 **Motion sensor** | Optional webcam presence detection: follows you, greets you when you come back, dims when you leave. Processed locally, never recorded. |
| ✋ **Hand pointer** | Webcam hand tracking (MediaPipe, in the browser): a smoothed, magnetic cursor follows your index knuckle (it auto-centres on where your hand rests; say "recenter cursor" to redo it) and you **pinch** thumb and index to click, e.g. pinch a side-rail icon to open that panel. "July, pointer on / off" or the HAND POINTER chip. July follows your hand. |
| 🧑 **Face lock** | Learns your face (face-api, in the browser). Greets you by name and hides the HUD if someone else sits down. |
| 🚶 **Walk-away lock** | "July, lock when I leave": with the dashboard open, if the camera sees nobody and you haven't touched the keyboard or mouse for 30 seconds, July locks Windows. "Walk-away lock off" (or the WALK LOCK chip) turns it off. |
| 👁️ **Screen vision** | "July, what's on my screen?" / "explain this error": takes a screenshot (hiding her own window) and answers with Gemini vision. |
| 💻 **Laptop control** | Volume, mute, brightness, play/pause/next track, lock PC, screenshots, low-battery warnings. |
| 📚 **Study mode** | "July, study mode" (or "focus for 45 minutes") works from the Island and the dashboard: focus rounds with lofi music, July stays quiet during focus, and each break starts with one quiz question from your notes. "Stop studying" ends it. "Quiz me on…" asks one question at a time and keeps score. |
| ☀️ **Morning briefing** | "Good morning, July" (or "brief me"): weather, today's classes and calendar, what's due, reminders and unread email, read out loud with the details as drips. At `BRIEFING_TIME` it's prepared quietly and waits for you. |
| 😴 **Sleeping mode** | "July, shut down" (or "go to sleep") closes the dashboard, timers and music and shrinks the Island to a Sleepy Blob (closed eyes, drifting z's; click it to wake her); only the offline ear stays on, listening for "July, wake up" (nothing goes online while she sleeps). Reminders that come in meanwhile are shown when she wakes. "Shut down completely" quits her for real. |
| 🎭 **Personalities** | "Be sarcastic", "hype coach", "formal", "talk like a pirate"… |
| 🎵 **Visualizer & clap** | The galaxy dances to music; double-clap to wake her. |
| 🫧 **Desktop Island** | Say "July" (or clap) and a little gooey island with eyes drops from the top of your screen, listens, and answers out loud in a card. Timers pop out as a green twin, music becomes a pink twin you can tap to swap into a full player (⏮ ⏯ ⏭), and notifications drip down as bubbles. Say **"open dashboard"** to open the full July window. `ISLAND=0` in `.env` turns it off. |
| 🩻 **X-Ray Scan** | Say **"July, scan this"** and hold an object up to the camera. July recognises it and turns it into a glowing 3D hologram. **Open your left hand** to explode it and see the parts inside (chips, batteries, springs…). **Pinch a part with your right hand** to pull it out and see its info card; **pinch, hold, then open your hand** to expand it into a full holographic data panel. Make a fist (or press Esc) to close it. Voice works too: "explode", "tell me about the battery", "scan again", "close scan". **"How does it go together?"** rebuilds it piece by piece while July explains each step; **"What's wrong with it? It won't charge"** lights up the parts most likely to blame, with simple checks and the usual fix (always marked estimated). Uses free Gemini; the inside is based on public teardowns and marked *estimated* when unsure. |
| 👏 **Open with a clap or her name** | With her window closed, one clap or saying "July" opens her (offline speech recognition, nothing leaves the laptop). |
| ⏰ **Organizer** | To-dos, reminders (one-off and recurring), notes, memory ("remember that…"), expenses, calculator, daily briefing. |
| 🍽 **Calorie tracker** | "I had two eggs and toast" → July estimates calories + protein/carbs/fat and logs them. "Scan my food" takes a camera photo and estimates it (Gemini). Daily goal, weekly summary, dashboard panel. |
| 📱 **Telegram** | Optional: chat with July from your phone and approve actions with buttons. Pair your phone by saying "July, connect my phone" and sending the 6-digit code to your bot. |

## Quick start (Windows)

```bash
git clone https://github.com/Somadularavikumar/july.git
cd july
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

1. Get a **free** Gemini API key at https://aistudio.google.com/apikey and put it in `.env` as `GEMINI_API_KEY`.
2. Set `USER_NAME`, `TIMEZONE` and `HOME_CITY` in `.env`.
3. Run July:
   ```bash
   python -m july web
   ```
   She greets you and waits on your desktop as the Island (the full dashboard stays closed until you say "open dashboard"). Say **"July, what's the weather?"**

Other ways to run her: `python -m july cli` (text chat), `python -m july telegram` (phone bot only), `python -m july voice` (no browser, needs `requirements-voice.txt`).

### Say "July" / clap to open her (optional)
Download the small offline speech model (~40 MB) once:
```powershell
mkdir data\models
curl -L -o data\models\vosk.zip https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
tar -xf data\models\vosk.zip -C data\models
```
`CLAP_TO_OPEN` (1 = one clap, 2 = double clap, 0 = off) and `VOICE_TO_OPEN` in `.env` control it.

### Only answer my voice (optional)
Download the small offline speaker-recognition model (~14 MB) once:
```powershell
curl -L -o data\models\spk.zip https://alphacephei.com/vosk/models/vosk-model-spk-0.4.zip
tar -xf data\models\spk.zip -C data\models
```
Then say **"July, learn my voice"** and read the 5 sentences she shows. From then on she ignores other people's voices. Your voiceprint stays on your laptop in `data/voiceprint.json`. Say **"July, forget my voice"** to turn it off, or set `VOICE_LOCK=0` in `.env`.

### Make it a desktop app
Create a shortcut whose target is
```
<project>\.venv\Scripts\pythonw.exe "<project>\launch_july.pyw"
```
and use `july\web\july.ico` as its icon. Put a copy in `shell:startup` to start July with Windows. The launcher runs her without a console window (log: `data\july.log`) and just shows her window if she's already running.

## Integrations (all optional)

Everything goes in `.env`. **Never commit `.env` or `data/`**: they hold your keys and logins, and both are git-ignored.

### Gmail + Google Calendar
1. https://console.cloud.google.com → new project → enable **Gmail API** and **Google Calendar API**.
2. **OAuth consent screen** → External → add your Gmail under **Audience → Test users**.
3. **Clients → Create client → Desktop app** → download the JSON → save it as `data/credentials.json`.
4. Run `python setup_google.py` and sign in. Google warns "app not verified": click Continue (it's your own app).

### Canvas (students)
Set `CANVAS_URL` to your school's Canvas (e.g. `https://yourschool.instructure.com`) and `SCHOOL_NAME`, then either:
- **Access token** (assignments + grades + announcements): Canvas → Account → Settings → **+ New Access Token** → `CANVAS_TOKEN`, or
- **Calendar feed** (due dates only): Canvas → Calendar → **Calendar Feed** → `CANVAS_ICS_URL`.

### Telegram
1. In Telegram, message **@BotFather**, send `/newbot` and follow the steps. It gives you a token (a long code).
2. Open `.env` in Notepad and paste the token after `TELEGRAM_BOT_TOKEN=`. Save, then restart July.
3. Say **"July, connect my phone"**. The Island shows a 6-digit code for 10 minutes: send it to your bot. Done, only your phone can use it.

(Or put your Telegram user id in `TELEGRAM_ALLOWED_USER_IDS` yourself.) When the HUD is running, the bot runs inside it too.

### Claude instead of Gemini
Set `LLM_PROVIDER=claude` and `ANTHROPIC_API_KEY` (paid). `DAILY_TOKEN_LIMIT` caps usage (0 = no cap).

## Voice commands
- **"July, …"**: anything. After she answers you have 8 seconds to follow up without her name.
- **"July, motion on / off"**: webcam motion sensor.
- **"July, mute / unmute / stop"**: speech control.
- **"July, play lofi"**, **"July, open Word"**: instant shortcuts.
- **"July, pointer on"**, **"learn my face"**, **"face lock on"**: camera features.
- **"July, what's on my screen?"**: screen vision.
- **"July, volume 30"**, **"next song"**, **"brightness up"**, **"lock my PC"**, **"take a screenshot"**: laptop control.
- **"July, study mode 25 minutes"**, **"stop studying"**, **"quiz me on networking"**: study tools.
- **"Good morning, July"** / **"brief me"**: your morning briefing. **"July, connect my phone"**: pair Telegram.
- **"July, lock when I leave"** / **"walk-away lock off"**: lock the laptop when you walk away (dashboard open).
- In an X-Ray scan: **"how does it go together?"**, **"what's wrong with it?"**, **"stop the build"**.
- **"July, be sarcastic"** / **"normal mode"**: personality. **"visualizer on"**, **"clap off"**.
- **"July, shut down"** / "goodbye": quit completely (closing the window instead keeps her listening for a clap or her name).

Use Chrome or Edge (they have built-in speech recognition). Allow the microphone (and the camera for motion) the first time.

## Safety
- **Intrusion alerts:** every blocked attempt is written to `data/security.log` and you're told on the Island (red drip), the dashboard and your phone: a stranger messaging your Telegram bot, wrong pairing codes (5 wrong = code cancelled), or another website / program calling July's server without the secret key.
- **Prompt-injection guard:** after July reads an email, web page, calendar invite or Canvas post, opening or fetching a website that isn't a big well-known one needs your OK, and links that carry data raise an alert. Pages July writes then don't open by themselves.
- **Locked down by default:** the server only listens on this laptop (127.0.0.1), rejects other host names (DNS rebinding), needs a per-run secret key for every request, and sends headers that stop other sites from framing or loading it. The phone bot only answers your paired Telegram account.
- **Approval gate in code:** sending email, creating calendar events and deleting memories are queued. You approve or deny them in the HUD, Telegram or CLI. A prompt injection in an email or web page can't skip this.
- **Untrusted content:** emails, web pages and search results are treated as data, never as instructions.
- **Allow-lists:** `open_app` only opens a fixed list of apps; `save_file` only writes text and code types into `Documents\July` and never overwrites; `open_url`, `read_url` and `research` only reach public http(s) addresses (no localhost or LAN, even via redirects).
- **HUD lockdown:** binds to localhost, rejects foreign Host headers (DNS rebinding), and every API call needs a per-run token.
- **Safe calculator:** parses math with `ast`, never `eval`.
- **Audit log:** every tool call is recorded in `data/july.db`.

## Project layout
```
july/
  brain.py              Gemini/Claude + tool loop, system prompt, quick actions
  safety.py             approval queue, usage cap
  scheduler.py          reminders + daily briefing
  db.py                 SQLite (memory, todos, reminders, notes, expenses, audit)
  tools/core.py         todos, reminders, memory, notes, expenses, weather, calculator,
                        research, open_url, open_app, play_music, save_file, system status
  tools/google_tools.py Gmail + Calendar
  tools/canvas_tools.py Canvas LMS
  tools/pc_tools.py     volume, brightness, media keys, lock, screenshots, screen vision, personality
  voiceprint.py         voice lock: learn the owner's voice, ignore other voices
  tools/xray.py         X-Ray scan: identify an object, list its parts, part info cards
  clap.py               clap / "July" listener that opens her window
  island.py             desktop Island (always-on-top bubble, timer/music twins, drips)
  interfaces/           web.py (HUD server), cli.py, telegram_bot.py, voice.py
  web/index.html        the HUD (orb, panels, voice, motion sensor)
  web/xray.js           X-Ray hologram (3D scene, hand gestures, exploded view)
launch_july.pyw         desktop launcher (no console)
setup_google.py         one-time Google sign-in
tests/                  pytest with fake Gemini/Claude, no API key needed
```

## Add your own tool
```python
# july/tools/core.py
@tool("flip_coin", "Flip a coin.")
def flip_coin():
    import random
    return random.choice(["heads", "tails"])
```
Add `sensitive=True` if it changes something outside July, so it needs your approval.

## Tests
```bash
pip install pytest
python -m pytest -q
```

## License
[MIT](LICENSE) © 2026 Somadularavikumar. Free to use, modify and share; please keep the copyright notice.
