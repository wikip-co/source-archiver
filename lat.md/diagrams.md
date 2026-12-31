# source-archiver diagrams

Follow [[operation|the operating guide]] alongside these views. The [editable gallery](https://github.com/wikip-co/source-archiver/tree/main/docs/diagrams) includes the source models and verification notes.

## Architecture

Identify the inputs, local processing and external dependencies.

![source-archiver Architecture](../docs/diagrams/architecture.png)

## Flow and failure paths

Follow a successful operation and its early exits.

![source-archiver Flow and failure paths](../docs/diagrams/flow.png)

## Module dependencies

Locate the code responsible for each handoff.

![source-archiver Module dependencies](../docs/diagrams/modules.png)

## Command entry points

Match the command or control to its implementation.

![source-archiver Command entry points](../docs/diagrams/cli.png)

## State machine

Check when the operation can finish or require intervention.

![source-archiver State machine](../docs/diagrams/lifecycle.png)

## Checked statechart

Inspect the modeled transitions alongside the bounded verification report.

![source-archiver Checked statechart](../docs/diagrams/statechart.png)
