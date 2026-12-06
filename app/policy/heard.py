from __future__ import annotations

# Canonical defect -> forms that show it was said (lower-case, any script).
DEFECT_FORMS: dict[str, tuple[str, ...]] = {
    "chatter": ("chatter", "chater", "चैटर", "चेटर", "चटर", "ચેટર", "ચૅટર", "ચટર", "mark",
                "मार्क", "માર્ક"),
    "burr": ("burr", "bur", "बर", "बुर", "બર", "બુર"),
    "oval": ("oval", "ओवल", "ओवेल", "ओवलिटी", "ઓવલ", "ઓવેલ"),
    "taper": ("taper", "टेपर", "टैपर", "ટેપર", "ટૅપર"),
}  # fmt: skip


def known_defect(defect: str) -> str | None:
    """The canonical name of a defect FloorVox knows how to check, or None."""
    text = defect.casefold()
    for name, forms in DEFECT_FORMS.items():
        if any(form in text for form in forms):
            return name
    return None


def defect_was_said(defect: str, said: str) -> bool | None:
    """True if the supervisor's words contain the defect, False if not, None if FloorVox has no
    spoken forms for this defect (then it cannot check, and the read-back is the safeguard)."""
    name = known_defect(defect)
    if name is None:
        return None
    heard = said.casefold()
    return any(form in heard for form in DEFECT_FORMS[name])
