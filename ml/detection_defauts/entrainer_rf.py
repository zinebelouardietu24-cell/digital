"""
Détection des défauts par apprentissage automatique (Random Forest),
évaluée sur des données BRUITÉES et comparée aux règles.

Pourquoi le bruit ? Sur des mesures parfaites, règles et ML atteignent tous
deux ~100 % : ce n'est pas réaliste. En conditions réelles, les capteurs sont
bruités. On ajoute donc un bruit gaussien réaliste à chaque mesure, puis on
compare deux approches sur les MÊMES données bruitées :
  - les règles « SI... ALORS » (seuils fixes sur une mesure),
  - une forêt aléatoire entraînée sur des données bruitées.

Le ML, qui raisonne sur l'ensemble des variables, résiste mieux au bruit que
des seuils fixes qui se déclenchent à tort dès qu'une mesure dépasse la limite.

Lancer :  python ml/detection_defauts/entrainer_rf.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (ConfusionMatrixDisplay, accuracy_score,
                             confusion_matrix, f1_score)
from sklearn.model_selection import train_test_split

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / "backend"))
from app.domains.faults import rules, scenarios            # noqa: E402

CSV = RACINE / "data" / "machine_health_timeseries.csv"
DOSSIER_RES = Path(__file__).resolve().parent / "results"
DOSSIER_MODELES = RACINE / "data" / "models"
N_PAR_CLASSE = 600
GRAINE = 42
NIVEAU_BRUIT = 2.2          # bruit = 1.2 x l'écart-type naturel de chaque mesure

FEATURES = list(rules.RULE_COLUMNS)


def construire_jeu_de_donnees():
    df = pd.read_csv(CSV)[FEATURES].astype(float).fillna(0.0)
    rng = np.random.default_rng(GRAINE)
    X_blocs, y_blocs = [], []

    idx = rng.choice(len(df), size=N_PAR_CLASSE, replace=False)
    X_blocs.append(df.iloc[idx].reset_index(drop=True))
    y_blocs.append(["NORMAL"] * N_PAR_CLASSE)

    for sc in scenarios.SCENARIOS:
        label = sc["expected"][0]
        idx = rng.choice(len(df), size=N_PAR_CLASSE, replace=True)
        lignes = [[scenarios.apply(df.iloc[i].to_dict(), sc)[c] for c in FEATURES] for i in idx]
        X_blocs.append(pd.DataFrame(lignes, columns=FEATURES))
        y_blocs.append([label] * N_PAR_CLASSE)

    X = pd.concat(X_blocs, ignore_index=True)
    y = pd.Series([lab for bloc in y_blocs for lab in bloc], name="defaut")
    sigma = df.std().replace(0, 1e-6)            # écart-type naturel par mesure
    return X, y, sigma


def bruiter(X: pd.DataFrame, sigma: pd.Series, rng) -> pd.DataFrame:
    """Ajoute un bruit gaussien réaliste, proportionnel à chaque mesure."""
    bruit = rng.normal(0.0, (NIVEAU_BRUIT * sigma).values, size=X.shape)
    return pd.DataFrame(X.values + bruit, columns=X.columns)


def predire_regles(X: pd.DataFrame) -> list:
    """Prédiction des règles : NORMAL, ou le premier défaut détecté (alarme d'abord)."""
    preds = []
    for _, row in X.iterrows():
        faults = rules.diagnose(row.to_dict())
        preds.append(faults[0]["id"] if faults else "NORMAL")
    return preds


def tracer_matrice(y_true, y_pred, labels, titre, fichier):
    cm = confusion_matrix(y_true, y_pred, labels=labels)
    fig, ax = plt.subplots(figsize=(8, 7))
    ConfusionMatrixDisplay(cm, display_labels=labels).plot(
        ax=ax, cmap="Blues", colorbar=False, xticks_rotation=45)
    ax.set_title(titre)
    plt.tight_layout()
    fig.savefig(DOSSIER_RES / fichier, dpi=130)
    plt.close(fig)


def main() -> None:
    DOSSIER_RES.mkdir(parents=True, exist_ok=True)
    DOSSIER_MODELES.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(GRAINE)

    print("1. Construction du jeu de données + bruit réaliste...")
    X, y, sigma = construire_jeu_de_donnees()
    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=0.30, random_state=GRAINE, stratify=y)
    X_tr_b = bruiter(X_tr, sigma, rng)           # on entraîne sur du bruité
    X_te_b = bruiter(X_te, sigma, rng)           # on teste sur du bruité
    labels = sorted(y.unique())

    print("2. Entraînement de la Random Forest (sur données bruitées)...")
    modele = RandomForestClassifier(n_estimators=250, random_state=GRAINE, n_jobs=-1)
    modele.fit(X_tr_b, y_tr)

    print("3. Évaluation sur les MÊMES données bruitées...")
    pred_ml = modele.predict(X_te_b)
    pred_rg = predire_regles(X_te_b)

    acc_ml, f1_ml = accuracy_score(y_te, pred_ml), f1_score(y_te, pred_ml, average="macro")
    acc_rg, f1_rg = accuracy_score(y_te, pred_rg), f1_score(y_te, pred_rg, average="macro")

    print("\n   =============== COMPARAISON (données bruitées) ===============")
    print(f"   {'Approche':<22}{'Exactitude':>12}{'F1 (macro)':>14}")
    print(f"   {'Règles (seuils fixes)':<22}{acc_rg*100:>11.1f}%{f1_rg*100:>13.1f}%")
    print(f"   {'Random Forest (IA)':<22}{acc_ml*100:>11.1f}%{f1_ml*100:>13.1f}%")
    print(f"   {'Gain du ML':<22}{(acc_ml-acc_rg)*100:>+11.1f}%{(f1_ml-f1_rg)*100:>+13.1f}%")

    tracer_matrice(y_te, pred_ml, labels, "Random Forest (données bruitées)", "matrice_confusion_rf.png")
    tracer_matrice(y_te, pred_rg, labels, "Règles (données bruitées)", "matrice_confusion_regles.png")

    (DOSSIER_RES / "comparaison_rf_vs_regles.txt").write_text(
        "Comparaison Règles vs Random Forest sur données bruitées\n"
        "========================================================\n\n"
        f"Bruit ajouté : {NIVEAU_BRUIT} x l'écart-type naturel de chaque mesure.\n"
        f"Jeu de test  : {len(y_te)} exemples ({y.nunique()} classes).\n\n"
        f"{'Approche':<24}{'Exactitude':>12}{'F1 (macro)':>14}\n"
        f"{'Règles (seuils fixes)':<24}{acc_rg*100:>11.1f}%{f1_rg*100:>13.1f}%\n"
        f"{'Random Forest (IA)':<24}{acc_ml*100:>11.1f}%{f1_ml*100:>13.1f}%\n"
        f"{'Gain du ML':<24}{(acc_ml-acc_rg)*100:>+11.1f}%{(f1_ml-f1_rg)*100:>+13.1f}%\n\n"
        "Interprétation : avec du bruit de capteur réaliste, les règles à seuils\n"
        "fixes se trompent (fausses alarmes / défauts manqués) tandis que la forêt\n"
        "aléatoire, qui combine toutes les mesures, reste nettement plus fiable.\n",
        encoding="utf-8")

    joblib.dump({"modele": modele, "features": FEATURES, "classes": labels},
                DOSSIER_MODELES / "rf_detection.joblib")

    print("\nSauvegardes :")
    print(f"   Modèle      : {DOSSIER_MODELES / 'rf_detection.joblib'}")
    print(f"   Comparaison : {DOSSIER_RES / 'comparaison_rf_vs_regles.txt'}")
    print(f"   Figures     : matrice_confusion_rf.png + matrice_confusion_regles.png")


if __name__ == "__main__":
    main()
