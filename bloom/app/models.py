"""The Claude models Bloom offers, by exact version. To add one, put its number first in its family."""

FAMILIES = {
    "haiku": ("Haiku", ("5-5", "4-5"), "Lightest on your plan, for quick tasks"),
    "sonnet": ("Sonnet", ("5-6", "5-5", "5", "4-6"), "A balance of speed and skill"),
    "opus": ("Opus", ("5-6", "5-5", "5", "4-8", "4-7", "4-6"), "The best pick if you're not sure"),
    "fable": ("Fable", ("5-2", "5-1", "5"), "Most capable, may need extra usage credits"),
}
EFFORTS = (("low", "Low"), ("medium", "Medium"), ("high", "High"), ("xhigh", "Extra"), ("max", "Max"))


def newest(family):
    return f"claude-{family}-{FAMILIES[family][1][0]}"


def split(model):
    """'claude-opus-4-8' -> ('opus', '4-8'). A model that isn't listed here keeps its own name."""
    family, _, version = model.removeprefix("claude-").partition("-")
    return family, version


def name(model):
    family, version = split(model)
    title = FAMILIES[family][0] if family in FAMILIES else family.capitalize()
    return f"{title} {version.replace('-', '.')}".strip()


def efforts(model):
    """The effort levels this version understands."""
    if model == "claude-haiku-4-5":
        return ()
    if model in ("claude-opus-4-6", "claude-sonnet-4-6"):
        return tuple(e for e in EFFORTS if e[0] != "xhigh")
    return EFFORTS


def effort(model, wanted):
    """The level to use: the wanted one, or the nearest below it that this version has."""
    have = [e for e, _ in efforts(model)]
    if not have or wanted in have:
        return wanted if have else None
    return "high" if wanted == "xhigh" else "low"


def about(family, version=""):
    """What to say under a model's name."""
    title, versions, words = FAMILIES[family]
    return words if version in ("", versions[0]) else f"An older version. {title} {versions[0].replace('-', '.')} is the newest"
