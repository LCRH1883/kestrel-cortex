"""Case notes: many dated notes per case, each linked to any records of the case.

No models of its own. A note is a Markdown ``drafts.WorkingDocument`` (autosave, revisions, archive, sync) and its
links are ``arguments.RecordLink`` rows, the same links every record's "Linked records" button shows.
"""
