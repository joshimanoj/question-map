# Answer status

- `answered`: later content resolves the requested substance.
- `partial`: any material part remains, the user rejects the answer, or a correction is incomplete.
- `open`: no later substantive answer exists.

Evaluate semantically across later turns. An interrupted question may be answered after `continue`. Merge repeated wording only when it pursues the same gap, and preserve the latest clear wording plus earlier aliases.

For every question retain a concise answer summary or remaining gap. Do not store complete assistant transcripts.
