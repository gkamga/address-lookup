"""address-lookup: batch owner-name search for Paulding County GA qPublic.

For every property record matching a list of owner names, extracts exactly:
owner(s) as recorded, property address, city, state, zip code, subdivision
(parcel identifiers are internal and omitted from result exports). Designed
to run as a hosted Docker container -- CLI one-off or API service. See README.md.
"""

__version__ = "1.0.0"
