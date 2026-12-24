"""Hypothesis settings: a slow CI machine is not a failure."""

from hypothesis import settings

settings.register_profile("properties", deadline=None)
settings.load_profile("properties")
