"""Lifecycle stages. One file per stage: ingested, classified, retained, held, disposed.

Supporting modules: timeline (stage log), lineage (derived artifacts and edges) and certificate
(disposal receipt). The orchestration that calls them is in app/service.py.
"""
