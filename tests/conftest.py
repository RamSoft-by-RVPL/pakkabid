"""The tests read a fixed set of real tenders whose closing dates pass as days go by: pin the app's
clock to a day they were all still open, so a test does not start failing on a later date."""
import os

os.environ.setdefault("PAKKABID_NOW", "2026-12-01T00:00:00")
