# PolyGate Registration Mock API

A simulation of university subject registration for testing student-facing applications and tool-using agents. Built for the PolyGate Stage 1 development assessment, it exposes a stateful REST API and an interactive browser-based review console.

**FastAPI · Python · OpenAPI · Docker · pytest**

> This is a student-developed mock service, not an official PolyU registration system. No real student records or live university systems are used.

## Highlights

- **Preview before confirmation:** detect timetable conflicts, eligibility constraints, credit limits and capacity restrictions before submitting a course cart. Editing a cart invalidates its previous preview.
- **Explicit registration lifecycle:** distinguish confirmed enrolment from waiting-list positions; only confirmed enrolment contributes to the formal timetable.
- **Controlled state changes:** use idempotency keys, versioned previews, and transactional rollback within a single in-memory scenario.
- **Scheduled waitlist promotion:** release seats, revalidate eligibility and promote queued students on a simulated clock, with in-app notifications.
- **Independent demonstrations:** 32 numbered groups can exercise the same scenarios without interfering with each other's sessions, carts, enrolments or queues.
- **Agent-friendly interface:** 39 documented business and control operations, structured responses and request IDs, plus interactive OpenAPI documentation.

## Quick start

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m app.demo
```

On Windows, activate the environment using `.venv\Scripts\activate` instead.

| URL | Purpose |
| --- | --- |
| [localhost:8000](http://127.0.0.1:8000/) | Review console (Chinese interface) |
| [localhost:8000/docs](http://127.0.0.1:8000/docs) | Interactive Swagger documentation |
| [localhost:8000/openapi.json](http://127.0.0.1:8000/openapi.json) | Machine-readable API specification |
| [localhost:8000/health/ready](http://127.0.0.1:8000/health/ready) | Readiness check |

The local demo prints a temporary operator token for advancing the simulation clock or resetting a scenario. To use a different port, run `python -m app.demo --port 8765`.

### Try a mock student session

Create a session against the local demo and copy the returned `data.access_token` into the next request:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/dev/mock-sessions \
  -H 'Content-Type: application/json' \
  -H 'X-Demo-Group: 1' \
  -d '{"student_id":"24200000d"}'

curl http://127.0.0.1:8000/api/v1/me \
  -H 'X-Demo-Group: 1' \
  -H 'Authorization: Bearer <access_token>'
```

Use the same `X-Demo-Group` header throughout a scenario. In the browser, open `/?group=1` to select group 1.

## Demonstration workflow

The synthetic fixture includes a student with 6 registered credits and another student occupying the final seat of a class.

| Action | Registered credits | Waitlist credits | Waitlist position |
| --- | ---: | ---: | --- |
| Initial state | 6 | 0 | — |
| Register APSS1A07 with a non-conflicting tutorial | 9 | 0 | — |
| Join the full APSS1A08 class | 9 | 3 | 2 |
| First student in the queue cancels | 9 | 3 | 1 |
| Seat is released and scheduled promotion runs | 12 | 0 | — |

The waitlisted subject does not appear on the formal timetable until promotion succeeds. The same scenario can be repeated independently in another demo group.

See the [step-by-step review guide (Chinese)](docs/usage-zh.md#分组演示满额候补) for the precise identities, components and operator controls.

## Architecture

```mermaid
flowchart TD
    UI[Browser review console] --> API[FastAPI REST endpoints]
    Agent[Agent or API client] --> API
    API --> Group[Demo group and session selection]
    Group --> Registration[Registration and waitlist logic]
    Group --> Planning[Study plan and curriculum logic]
    Registration --> Store[Isolated in-memory store]
    Planning --> Store
    Seed[Synthetic JSON fixture] --> Store
```

| Path | Responsibility |
| --- | --- |
| `app/main.py`, `app/contract.py`, `app/models.py` | Routes, request and response schemas, OpenAPI contract |
| `app/registration.py` | Validations, registration, waitlist and promotion |
| `app/planning.py` | Personal study plans and curriculum requirements |
| `app/store.py`, `app/scenarios.py` | State, idempotency, sessions and isolated demo scenarios |
| `app/data/` | Seed data, JSON schema and source index |
| `app/ui/` | Browser review console |
| `tests/` | Automated API and fixture regression tests |

The initial data includes 50 synthetic students, 30 programmes, 40 subjects and 50 teaching groups. Course codes and names reference public university catalogues; names of students, identities, individual records, scheduling, capacities and eligibility rules are synthetic. See the [data source index](app/data/MOCK_DATA_SOURCES_v0.4.json) and [data notes](docs/data-zh.md).

## Testing

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
```

The tests cover the OpenAPI contract, session isolation, timetable clashes, credit limits, preview invalidation, concurrent competition for the last seat, idempotency, waitlist transitions, group isolation and reset behavior. The GitHub Actions workflow runs the suite on Python 3.11 and 3.14.

## Docker

```bash
docker build -t polygate-registration-mock .
docker run --rm -p 127.0.0.1:8000:8000 polygate-registration-mock
```

The existing container configuration enables sandbox student login and uses one worker. It does not configure an operator token; numbered groups automatically advance to the next promotion round after eligible seat releases. For manual scenario controls use the local demo command instead.

## Documentation

- [Review and deployment guide (Chinese)](docs/usage-zh.md)
- [API design, workflow and data dictionary (Chinese)](docs/api-design-zh.md)
- [Synthetic data and provenance notes (Chinese)](docs/data-zh.md)
- [Data schema (JSON)](app/data/MOCK_DATA_SCHEMA_v0.4.json)

## Project scope and limitations

This prototype models one active semester and primarily supports manual CAR registration. It uses a single-process, single-worker in-memory store. All state and sessions are reset when the service restarts. Group numbers select independent demo scenarios, not security boundaries. Sandbox login and operator controls are intended for controlled demonstrations; the service should not be exposed as a production registration platform. It does not implement a real university login, persistent database, or full degree audit.

Project version: **0.4.1**.
