"""Safe demo-contact routing. Contacts must be consenting team test numbers."""

import os
import re

from app.models.incident import Category

_CONTACT_ENV_BY_CATEGORY = {
    "fire_smoke": "DEMO_FIRE_TEST_CONTACT",
    "road_accident": "DEMO_MEDICAL_TEST_CONTACT",
    "possible_visible_injury": "DEMO_MEDICAL_TEST_CONTACT",
    "other_hazard": "DEMO_OTHER_TEST_CONTACT",
}
_E164_PATTERN = re.compile(r"^\+[1-9][0-9]{7,14}$")


def get_demo_contact(category: Category) -> str | None:
    """Return a configured consenting test contact, never an authority number.

    Uncertain and no-clear-emergency categories deliberately have no automatic
    recipient. Configured values must be E.164 phone numbers and are never
    included in API responses or logs by this module.
    """
    # A single explicitly configured consenting demo number can receive every
    # prototype category, including the app's current AI-uncertain category.
    contact = os.getenv("DEMO_TEST_CONTACT", "").strip()
    env_name = "DEMO_TEST_CONTACT"
    if not contact:
        env_name = _CONTACT_ENV_BY_CATEGORY.get(category, "")
        if not env_name:
            return None
        contact = os.getenv(env_name, "").strip()
    if not contact:
        return None
    compact = re.sub(r"[\s()-]", "", contact)
    # For this India-based prototype, accept a national 10-digit mobile number
    # or its trunk-zero form and normalize before handing it to Twilio.
    if re.fullmatch(r"[6-9][0-9]{9}", compact):
        contact = f"+91{compact}"
    elif re.fullmatch(r"0[6-9][0-9]{9}", compact):
        contact = f"+91{compact[1:]}"
    else:
        contact = compact
    if not _E164_PATTERN.fullmatch(contact):
        raise ValueError(f"{env_name} must be an E.164 test contact number")
    return contact
