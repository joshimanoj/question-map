# Artifact output

Create the editable HTML fragment in the current thread-scoped visualization directory. Render it as a complete standalone HTML file in the current task's user-facing output directory. In projectless Codex tasks, use the provided `outputs` directory; otherwise use the designated output directory or `outputs/` under the task working directory.

Use one stable filename:

```text
outputs/live-question-map.html
```

Use the plugin's deterministic renderer; do not design or generate renderer code during skill invocation:

```text
python3 ${PLUGIN_ROOT}/scripts/render_question_map.py <graph-state.json> <standalone-output.html> --fragment <thread-visualization-fragment.html>
```

Validate that the standalone file contains the current conversation ID and freshness metadata. Do not load the visualization skill, do not emit `::codex-inline-vis` in artifact mode, and do not rebuild the visual implementation. Return one Markdown link to the absolute local HTML file so Codex opens it in the right-hand file panel.

The file must work without host APIs. If `window.openai.sendFollowUpMessage` exists, use it; otherwise copy the exact follow-up with `navigator.clipboard.writeText`. If clipboard permission fails, expose the prompt in a visible selectable text field.
