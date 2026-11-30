"""Narrow sub-facades over ``Entity``'s delegating property clusters.

The public ``Entity`` surface is unchanged: each facade owns one cluster's
implementation, and ``Entity`` keeps one-line delegating properties so callers,
tools and tests see the same attribute names.
"""
