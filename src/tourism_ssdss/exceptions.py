"""Errors shared by application boundaries, compatible with ValueError handlers."""


class ConfigurationError(ValueError):
    """A configuration cannot be interpreted safely."""


class EligibilityError(ValueError):
    """Eligibility inputs or rules are invalid."""


class NormalisationError(ValueError):
    """Normalisation inputs or specifications are invalid."""


class AggregationError(ValueError):
    """A scenario cannot be resolved or aggregated."""
