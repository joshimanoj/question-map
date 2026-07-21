# Question Map for Codex

Question Map turns a long Codex conversation into a persistent, clickable map of the questions you asked. It captures questions immediately, then refines their hierarchy, relationships, answer status, summaries, and remaining gaps in the background.

## What it does

- Captures explicit questions and explanation/comparison requests deterministically.
- Writes the stable `outputs/live-question-map.html` before semantic refinement finishes.
- Preserves stable question IDs across updates.
- Maps parent/child structure and typed links such as dependencies and clarifications.
- Shows answered, partial, and open questions.
- Refreshes the open map while refinement is pending and stops when current.
- Runs only in tasks where you explicitly enable continuous tracking.

## Install

Add this GitHub repository as a Codex plugin marketplace, then install the plugin:

```bash
codex plugin marketplace add joshimanoj/question-map
codex plugin add question-map@question-map
```

Restart Codex and start a new task after installation. In the Codex app, review and trust the plugin's `Stop` hook through `/hooks` when prompted.

## Use

Start continuous tracking in the current task:

```text
$question-map:start
```

Show the current map:

```text
$question-map:show
```

Create a one-time map without continuous tracking:

```text
$question-map:map
```

Stop continuous tracking:

```text
$question-map:stop
```

The stable map is written to `outputs/live-question-map.html` in the task workspace.

## How it works

1. A fast deterministic stage captures the completed user turn and renders the provisional map.
2. A separate low-reasoning semantic worker refines batches of at most two turns.
3. A single locked writer merges semantic patches without replacing newer provisional nodes.
4. If refinement times out or fails, the provisional map remains intact and retryable.

## Requirements

- Codex CLI or the Codex desktop app with plugin support.
- Python 3.10 or newer.
- Permission to run the plugin's local lifecycle hook.

## Development

Run the test suite:

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
