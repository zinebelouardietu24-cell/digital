"""
Détection des défauts par apprentissage automatique (Random Forest).

Ce module est l'équivalent « IA » de `rules.py` : au lieu d'appliquer des
règles « SI... ALORS », il charge un modèle entraîné (une forêt aléatoire) et
prédit directement le type de défaut à partir des mesures des capteurs.

Le modèle est produit par `ml/detection_defauts/entrainer_rf.py` et sauvegardé
dans `data/models/rf_detection.joblib`.

`diagnose()` renvoie exactement le même format que `rules.diagnose()`, afin que
le service de détection puisse passer d'une approche à l'autre sans rien changer
d'autre. Si le modèle ou scikit-learn n'est pas disponible, la fonction renvoie
`None` : le service se rabat alors automatiquement sur les règles.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.domains.faults import rules

logger = logging.getLogger(__name__)

# data/models/rf_detection.joblib (à la racine du projet)
_MODELE_PATH = Path(__file__).resolve().parents[4] / "data" / "models" / "rf_detection.joblib"

ALARME = "alarme"
ALERTE = "alerte"
_SEUIL_ALARME = 0.90           # confiance au-dessus de laquelle on passe en alarme

# métadonnées des défauts, réutilisées depuis les règles (libellés, équipement...)
_META = {r["id"]: r for r in rules.RULES}

_bundle = None                 # modèle chargé (mis en cache)
_indisponible = False          # vrai si le chargement a échoué


def _charger():
    """Charge le modèle une seule fois. Renvoie None si indisponible."""
    global _bundle, _indisponible
    if _bundle is not None:
        return _bundle
    if _indisponible:
        return None
    try:
        import joblib
        _bundle = joblib.load(_MODELE_PATH)
        logger.info("Modèle de détection (Random Forest) chargé : %s", _MODELE_PATH)
        return _bundle
    except Exception as exc:                       # fichier absent, sklearn manquant...
        _indisponible = True
        logger.warning("Détection IA indisponible (%s) — repli sur les règles.", exc)
        return None


def disponible() -> bool:
    return _charger() is not None


def diagnose(values: Dict[str, float], deja_actifs: Optional[set] = None) -> Optional[List[Dict[str, Any]]]:
    """Prédit le défaut courant à partir des mesures.

    Renvoie une liste de défauts (même format que `rules.diagnose`), ou `None`
    si le modèle n'est pas disponible (le service se rabattra sur les règles).
    """
    bundle = _charger()
    if bundle is None:
        return None

    import pandas as pd
    modele, features = bundle["modele"], bundle["features"]
    x = pd.DataFrame([[float(values.get(c, 0.0) or 0.0) for c in features]], columns=features)

    classe = modele.predict(x)[0]
    if classe == "NORMAL":
        return []

    # confiance de la prédiction -> niveau alerte / alarme
    try:
        proba = float(max(modele.predict_proba(x)[0]))
    except Exception:
        proba = 1.0
    level = ALARME if proba >= _SEUIL_ALARME else ALERTE

    meta = _META.get(classe)
    if meta is None:                               # classe sans métadonnée connue
        return [{"id": classe, "equipment": "?", "equipment_name": "?", "fault": classe,
                 "level": level, "value": None, "unit": "", "condition": "",
                 "source": "Modèle Random Forest", "action": "", "confidence": round(proba, 3)}]

    return [{
        "id": meta["id"], "equipment": meta["equipment"], "equipment_name": meta["equipment_name"],
        "fault": meta["fault"], "level": level,
        "value": rules._v(values, meta["measure"]), "unit": meta["unit"],
        "condition": meta["condition"],
        "source": "Modèle Random Forest (apprentissage automatique)",
        "action": meta["action"], "confidence": round(proba, 3),
    }]
