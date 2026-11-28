# FirstPR documentation

## Use it

| Doc | Read it when you want to... |
|---|---|
| [Getting started](getting-started.md) | install, pick a key (free or paid), run it, and fix common errors |
| [Real examples](examples/) | see unedited briefs the agent wrote, each checked by hand |

## Understand it

| Doc | Read it when you want to... |
|---|---|
| [Architecture](architecture.md) | see how the agent loop, tools and guardrails fit together (with diagrams) |
| [Design decisions](decisions.md) | know *why* it's built this way |
| [Eval results](eval-results.md) | see how well it does on real fixed issues, including every miss |
| [Roadmap](roadmap.md) | see what's done and what's next |

## Design docs

Each big feature started as a design doc.

| Doc | Feature |
|---|---|
| [v1: Docker sandbox](design/v1-docker-sandbox.md) | running installs and tests in a locked-down container |
| [v2: Web app](design/v2-web-app.md) | the browser app, its cost limits, and deploying it to Render |
| [v3: Evals](design/v3-evals.md) | scoring briefs against merged fixes without leaking them |
| [Memory](design/memory.md) | remembering briefed, taken and rejected issues |

## Contribute

| Doc | Read it when you want to... |
|---|---|
| [Contributing](../CONTRIBUTING.md) | add a tool, change the prompt, run tests and lint |
| [Changelog](../CHANGELOG.md) | see what changed in each version |
| [Portfolio notes](portfolio.md) | write the resume bullet and prepare for interviews |

**Viewing the diagrams:** GitHub draws the Mermaid diagrams automatically. In VS Code, install
the *Markdown Preview Mermaid Support* extension, then press `Ctrl+Shift+V` on any doc.
