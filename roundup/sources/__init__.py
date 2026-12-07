"""Every data source lives behind this package.

Each module turns one snapshot (files in data/raw/ or data/sample/) into rows
of the unified event model in roundup/schema.py. Moving to live connections
(Microsoft Graph, BigQuery) means replacing these loaders; pages and rules
don't change.
"""
