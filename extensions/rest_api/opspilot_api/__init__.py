"""OpsPilot verification API: an extension outside src/ (docs/agent/REST_API_DESIGN.md).

It imports the frozen `opspilot` package and changes nothing in it, so the M2 freeze hashes don't move. It is not
part of the measured study."""

API_VERSION = "0.1.0"
