---
name: Bug report
about: Report a problem so we can fix it
title: "[Bug]: "
labels: bug
---

## Describe the bug

A clear and concise description of what the bug is.

## To reproduce

Steps to reproduce the behavior:

1. ...
2. ...
3. ...

> **Note:** the Streamlit app is a client to a separately running DBOS worker.
> Please confirm the worker (`example/worker.py` or your own) was running and
> reachable, and that both share the same `DBOS_SYSTEM_DATABASE_URL`.

## Expected behavior

What you expected to happen.

## Actual behavior

What actually happened. Include the full error/traceback if there is one.

## Environment

- `streamlit-dbos` version:
- Python version:
- `streamlit` version:
- `dbos` version:
- System database: SQLite / Postgres
- OS and browser:

## Logs / screenshots

Add any relevant worker logs, Streamlit logs, or screenshots.
