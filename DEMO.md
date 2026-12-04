# Route Ready demo

**Recording target · 1 minute 45 seconds.** Use a real phone on speaker and capture the phone interface and the SQLite ledger. Use a caller with no North Loop assignment for tomorrow. Keep the demo account and caller information out of the camera frame or mask it in editing. Use the built-in phone interface only as needed to show the call working.

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:15 | Title card and empty ledger for the rehearsal database, or the current row count. | “When a route loses its driver, a small dispatch team needs a replacement fast. Route Ready checks the roster over a phone call.” |
| 0:15–0:40 | Dial the Twilio number. Let the greeting finish, then pause for the proposal. | “Who can cover North Loop?” The agent offers Maya Ortiz for North Loop tomorrow at 9 a.m. Eastern. |
| 0:40–1:00 | Refresh the ledger before speaking, then refresh after the agent acknowledges. | “Confirm assignment.” Repeat “Confirm assignment” and show that the ledger still has just one new row. |
| 1:00–1:20 | Stay on the call and give a deliberately incomplete route name. Pause for the question. | “Who can cover North?” The agent asks “North Loop or North Express?” End the call. |
| 1:20–1:45 | Show the architecture diagram. | “Twilio Conversation Relay turns speech into text and reads the replies aloud. A model interprets the request. The roster checks qualifications, shifts, and overlapping work, and SQLite records the assignment after explicit confirmation.” |

## Judge testing instructions

Dial the number listed on Devpost. Say “Who can cover North?” to hear the clarification. Say “North Loop” and wait for the driver, route, and time. Say “Confirm assignment.” A repeat confirmation should acknowledge the existing booking. If North Loop already has a booking from your phone for the current demo date, try “Airport Loop.” Ask for “River Run” to hear the no-availability response.

## Devpost description

Route Ready is a hands-free dispatch assistant for small delivery fleets. A dispatcher calls a Twilio number and asks who can cover a route. The agent checks a fictional roster for vehicle qualifications, shift coverage, and overlapping assignments. It proposes one driver, reads back the route and time, and saves the booking only after the caller says “confirm assignment.” If a route name could refer to two runs, Route Ready asks which one the dispatcher means. Twilio Conversation Relay handles live speech and interruptions. FastAPI coordinates the call, and SQLite rechecks availability before saving the assignment.

## Architecture diagram

```mermaid
flowchart LR
  Caller[Dispatcher phone] <-->|Live speech| Twilio[Twilio number + Conversation Relay]
  Twilio <-->|WebSocket transcripts and speech replies| App[FastAPI dispatch agent]
  App <-->|Constrained lookup tool call| Model[OpenAI model]
  Roster[Synthetic roster] --> App
  App <-->|Availability checks and confirmed writes| DB[(SQLite)]
```
