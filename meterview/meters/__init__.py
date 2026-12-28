"""Meter drivers.

The rest of the app only uses the Meter interface in base.py, so adding a meter
means adding one file here and listing its class in METERS. The Fluke 289 also
answers QM and ID, but at 115200 baud and with a longer QM reply.
"""
from .base import Meter, Reading
from .fluke189 import Fluke189

METERS = [Fluke189]

__all__ = ["METERS", "Meter", "Reading", "Fluke189"]
