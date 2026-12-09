"""Session de démonstration jetable (tests d'interface, captures) : dossiers XDG dans un dossier temporaire, rien
du vrai compte. À appeler AVANT d'importer eole."""

import os


def setup(base: str) -> dict:
    home = os.path.join(base, "home")
    os.makedirs(home, exist_ok=True)
    for k, sub in (("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"), ("XDG_CACHE_HOME", ".cache")):
        os.environ[k] = os.path.join(home, sub)
        os.makedirs(os.environ[k], exist_ok=True)
    os.environ["HOME"] = home
    return {"base": base, "home": home}
