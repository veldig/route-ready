# Route Ready

Route Ready is a hands-free dispatcher for a fictional small delivery fleet. Call the demo number, ask who can cover a route, and hear one eligible driver and the departure time. Say **“confirm assignment”** to save the assignment, or **“cancel”** to discard the offer. Try **“Who can cover North?”** to hear a clarification.

This is a new Track 1 entry for the Twilio Voice AI Hackathon. The roster and schedule are synthetic.

## How a call works

1. A Twilio number sends an inbound webhook to FastAPI. The returned TwiML opens a Conversation Relay WebSocket. Relay transcribes speech, plays replies, and reports interruptions.
2. The app resolves route names against the demo catalog. In live mode an OpenAI function call interprets the lookup request within those candidates. The lookup checks driver qualification, shift, existing commitments, and assignment overlaps. A template reads the selected name, route, and time aloud.
3. An explicit confirmation triggers a SQLite write transaction that rechecks coverage and collisions before inserting. An interrupted readback must be replayed before the offer can be confirmed. Repeat confirmations acknowledge the saved assignment. Hanging up or canceling clears an open offer.

The demo uses tomorrow’s fixed schedule in Indianapolis time. Each inbound caller gets an independent copy of the fictional fleet so judges can try the same scenario. A keyed digest of the caller number scopes the SQLite rows, with the call ID used when there is no usable number. The app stores neither audio nor transcripts. The live model receives route-request text. Confirmations, cancellations, and writes are handled by Python. The call has a three-minute limit and ends after about 50 seconds without a Relay event.

| Route | Departure (Eastern) | Fresh demo result |
| --- | --- | --- |
| North Loop | 9 a.m. | Maya Ortiz |
| North Express | 10 a.m. | Maya Ortiz, unless she already has an overlapping run |
| Airport Loop | 11 a.m. | Devon Park |
| River Run | 9 a.m. | No qualified driver is free |

## Run locally

Use Python 3.11 or later. The project was checked with Python 3.14.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --ws websockets-sansio
```

In a second terminal in the repository directory, run `.venv/bin/python mock_call.py`. The rehearsal sends sample Conversation Relay events through the running app and prints what would be spoken. It uses a fresh simulated caller for each run. Local mode needs no accounts and uses a deterministic parser. Keep local mode on loopback.

Use this read-only command to inspect the ledger while rehearsing. Replace the path if you set `DISPATCH_DB`.

```sh
sqlite3 -readonly -header -column instance/dispatch.sqlite3 \
  'SELECT service_date, route_id, driver_id, start_minute FROM assignments ORDER BY rowid;'
```

Tests cover TwiML, signed webhook and WebSocket fixtures, a mocked model function call, invalid model selections, model failure, ambiguity, unavailable drivers, cancellations, interruptions, repeated confirmations, hangups, and competing writes.

## Enable a real phone call

1. **Twilio account owner** · Register on Devpost. Request the promo code if eligible and upgrade the Twilio account. In the new Twilio Console, open **Communications → Voice → Settings → Privacy & Security**, accept the Voice AI/ML addendum, and save. Select an active voice-capable US local number or provision one. [Conversation Relay onboarding](https://www.twilio.com/docs/voice/conversationrelay/onboarding)
2. **API account owner** · Create a restricted-use OpenAI project key with billing and access to `gpt-5.4-mini`. Put the key, the Twilio Account SID, and the Twilio Auth Token in the host's secrets store or in a local `.env` copied from [the example](.env.example). Set `PUBLIC_BASE_URL` to a bare public HTTPS origin, without a trailing slash or path. The same origin must accept WebSocket upgrades. [Model documentation](https://developers.openai.com/api/docs/models/gpt-5.4-mini)
3. **Start the app** · Stop the local-mode process. Load the secrets and start the app. For a first call from a laptop, install and authenticate ngrok, run `ngrok http 8000` in a separate terminal, and use its forwarding HTTPS origin as `PUBLIC_BASE_URL` before starting Uvicorn. [ngrok quickstart](https://ngrok.com/docs/start)

   ```sh
   set -a
   source .env
   set +a
   python -m uvicorn app:app --host 127.0.0.1 --port 8000 --ws websockets-sansio
   ```

   Check `https://YOUR-HOST/health` for `{"status":"ok","mode":"live"}`. For an always-on host, use its configured bind address and port, and set `DISPATCH_DB` to a path on persistent storage.
4. **Twilio account owner** · In **Communications → Voice → Phone Numbers → Active Numbers**, open the number’s voice configuration. Set **A call comes in** to **Webhook**, enter `https://YOUR-HOST/voice`, choose **HTTP POST**, and save. If using a TwiML App instead, set that URL and method on the app and assign the app to the number. Use the same account or subaccount for the number and the configured credentials. [Incoming-call webhook setup](https://www.twilio.com/docs/voice/tutorials/how-to-respond-to-incoming-phone-calls)
5. **Run the live smoke test** · Dial from a regular phone. Ask for North Loop, confirm after the full readback, and confirm again. Check the ledger for exactly one new North Loop row. Call again and ask for North, then River Run. Listen for the two choices, then the no-driver reply. Try talking over an offer and verify that a truncated readback is repeated before it can be confirmed. If the call drops before the greeting, check the Twilio call log and the WebSocket handshake. If the greeting works but a full route name keeps prompting for clarification, check model access or API billing and app logs. Capture the live call for the public video after these checks.
6. **Keep it reachable for judging** · Use a stable HTTPS/WSS host, persistent database, and funded accounts through **February 16, 2027 at 8:00 p.m. Indianapolis time**. Test from a phone outside the developer setup. Submit the dial-in number and simple test phrases from the [demo script](DEMO.md). No application login or caller allowlist is needed.

### Automated live smoke test

Use a second Twilio number or an existing verified outgoing caller ID for `TWILIO_TEST_FROM`. Set `TWILIO_TEST_TO` to the Twilio demo number on the same account, with its direct POST webhook from step 4. Use the same local `DISPATCH_DB` for Uvicorn and the test, preferably a fresh rehearsal database if you already assigned North Loop from this caller. Load `.env` as above in both terminals.

Run `python live_smoke.py` to preview the spoken script for free. Run `python live_smoke.py --place-call` to initiate one billable test call. The script speaks the ambiguous request, clarifies it, and says “confirm assignment” twice. It checks that the call completed and that SQLite contains exactly one expected row. It does not record audio or score the spoken replies.

## Eligibility and cost

Official rules checked December 4, 2026. The submission deadline is **January 25, 2027 at 8:00 p.m. Indianapolis time (5:00 p.m. Pacific)**. The judging period ends February 16 at 5:00 p.m. Pacific. [Official rules](https://twilio.devpost.com/rules)

| Eligible integration | Current dial-in trial path |
| --- | --- |
| Conversation Relay | Upgrade required. Twilio lists 30 post-upgrade Relay minutes. |
| Twilio Agent Connect | Its Voice channel uses Relay, so the same Relay upgrade applies. |
| Media Streams | Current custom Voice trial blocks `<Stream>`. Twilio lists 30 post-upgrade Media Streams minutes. |
| Elastic SIP Trunking | Current product limits say upgrade required. Older help material describes a restricted legacy trial, which would still limit who can dial. |

Sources · [Current Voice trial](https://www.twilio.com/docs/usage/trials/try-out-voice) · [Post-upgrade allocations](https://www.twilio.com/docs/usage/trials#post-upgrade-free-unit-allocations) · [Agent Connect Voice](https://www.twilio.com/docs/conversations/agent-connect/channels) · [SIP product limits](https://www.twilio.com/docs/sip-trunking/scale-and-limits)

Direct Conversation Relay has the fewest moving parts for this FastAPI app. Current US list pricing after free units is **$0.0785 per inbound local call minute** ($0.07 Relay plus $0.0085 Voice), **$1.15 per month** for a US local number, plus OpenAI tokens and any hosting fees. Confirm the starting balance and payment details in Console before upgrade. [Twilio US rates](https://www.twilio.com/en-us/voice/pricing/us) · [Twilio upgrade](https://www.twilio.com/docs/usage/tutorials/how-to-use-your-free-trial-account) · [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini)

Registered eligible entrants can request a **$25 Twilio promo** while codes last. The request cutoff is **January 22 at 3:00 p.m. Indianapolis time**, with three business days requested for processing and a December 23–January 4 fulfillment pause. Apply the code during upgrade or through **Billing → Add Funds → Promo Code** on an upgraded account. The promo expires at the submission deadline, before judging. [Credit request form](https://forms.gle/31np6HKwna7f36hx7) · [Official rules](https://twilio.devpost.com/rules)

## Submission checklist

- [ ] Publish this repository on GitHub, GitLab, or Bitbucket with the [MIT license](LICENSE), source, roster, and instructions. Verify the host detects the license.
- [ ] Record an actual phone call and publish the video publicly on YouTube. Keep the English video under three minutes and use material you have permission to include.
- [ ] Paste the project description, public repository URL, YouTube URL, and active phone number into Devpost under **Track 1 · The Voice AI Agent**. Include the test phrases and fill in any other required form fields. The architecture diagram in [DEMO.md](DEMO.md) is optional.
- [ ] Recheck judge access outside your setup and keep the project available without application fees, credentials, or caller verification through the judging deadline.

[Official requirements and judging rules](https://twilio.devpost.com/rules)
