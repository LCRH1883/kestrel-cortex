"""The search app has no tables of its own: it reads scoped records through search.service.

Its migrations add the full-text GIN indexes on extraction.SourceBlock and
drafts.WorkingRevision.
"""
