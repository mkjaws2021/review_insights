"""Exceptions that review-insights raises for a caller to handle."""


class ReviewInsightsError(Exception):
    """Failure the user can act on, with a message written for them."""


class ConfigError(ReviewInsightsError, ValueError):
    """Configuration that is missing, unreadable, or invalid."""
