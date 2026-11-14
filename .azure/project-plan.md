# JobSearch Web Project Plan

## Status

Approved by the user for implementation.

## Goal

Create a local web application under `JobSearch_Web` that collects job-search
pipeline inputs, runs the existing `JobSearch_Agent` pipeline, and displays the
generated JSON results in a rich data table.

## Architecture

- React and TypeScript frontend in `JobSearch_Web/frontend`.
- FastAPI backend in `JobSearch_Web/backend`.
- The backend imports and invokes the existing pipeline nodes in process. It
  must not invoke an unrelated pipeline or duplicate step business logic.
- Read the JSON file produced by the existing exporter and return its run
  metadata and jobs to the frontend.
- Local development only; no cloud deployment or database is in scope.

## User experience

- Form fields correspond to the demo's initial state:
  role title, description, location, remote preference, date window, maximum
  results, maximum active sources, country, and excluded sources.
- Generate a run ID and start timestamp for each submitted run.
- Show running/loading, success, error, and empty-results states.
- Render a responsive, searchable, sortable, filterable, paginated jobs table.
- Do not display `job_id` in the table.
- Put a `View` button at the right side of every row. Activating it displays the
  selected job's description in a detail panel or dialog.
- Provide access to the generated JSON export.

## Integration and validation

- Preserve the existing pipeline's state and warning/error behavior as closely
  as practical when running its nodes from the API.
- Validate the request on the backend and avoid exposing arbitrary file paths.
- Verify frontend build/type checks and backend tests or import checks.
- Document local setup and run commands.
