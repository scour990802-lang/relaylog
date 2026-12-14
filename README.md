# RelayLog

RelayLog is a local work journal for teams of people and AI agents. Track who owns a task, why it stopped, and what was handed off without giving the dashboard access to chat histories or API keys.

## Try it with synthetic data

Requires Python 3.9+ with SQLite 3.24+ (no pip packages, account or API key). From this directory, run `python3 demo.py` to open a temporary demo in your browser. To use a persistent demo database instead:

```sh
python3 relaylog.py --db demo.sqlite import examples/demo.ndjson
python3 relaylog.py --db demo.sqlite serve
```

Open http://127.0.0.1:8765. Filter by state, expand event history, or refresh after new events arrive. Press Ctrl+C to stop. Use a different port with `serve --port 8766`. On Windows use `py -3` instead of `python3` if needed. For your work, choose a different database path; demo events never enter it automatically.

## Connect an existing worker

Your app remains responsible for calling models, mapping permissions and assigning the work. Have it send a versioned JSON event to `python3 relaylog.py --db work.sqlite append` on standard input, or call `relaylog.append_many(path, events)` from Python. No inbound write endpoint is required. `list` exports the current task states and their original history (with server-side reception stamps) as JSON; query-only browser endpoint: `GET /api/tasks` on loopback.

Example created event:

```json
{"v":1,"event_id":"req-001","task_id":"demo-task","type":"created","actor":"Coordinator","title":"Check release notes","assignee":"Reviewer"}
```

- Always provide `v: 1`, `event_id`, `task_id`, `type` and `actor`. IDs are 1–96 characters and start with an ASCII alphanumeric; later characters may include `_.:-`. `actor` identifies the producer; it is not authentication.
- `created` requires `title` and `assignee`; `handed_off` requires `assignee`. Any event may carry a short, optional `note`. Put a safe result summary or next action in it, not a private transcript or secret.
- Flow: new → queued → running → done/failed/blocked. A blocked task can resume with `started`. Queued, running, blocked, or failed tasks can be handed off and returned to queued; done is terminal.
- Reuse the same `event_id` and exact fields when retrying the same delivery. Identical retries do not add records; different content with that ID is rejected. Prepare events in causal order; invalid transitions are not reordered. NDJSON import is all-or-nothing.
- The server listens only on `127.0.0.1` and has no multi-user authentication. Do not expose it through a proxy or tunnel. Database files contain your work notes and are excluded from Git by default. Treat them as local private data.

## Development

```sh
python3 -m unittest discover -s tests -v
```

There are no external model calls, no dependency on Jarvis, and no direct ChatGPT/Dot or desktop-control adapter. The event interface is the integration boundary. File an issue or propose a small change with a test when the project is published. MIT licensed.

