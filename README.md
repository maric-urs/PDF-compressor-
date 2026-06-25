# PDF Compressor & Splitter

Outil web dockerisé pour compresser des PDF à une taille cible et/ou les découper en plusieurs parties.

## Fonctionnalités

- **Compression** : réduit un PDF pour approcher une taille cible (en Mo)
- **Découpage** : divise un PDF en plusieurs fichiers de N pages
- **Combiné** : compresse puis découpe en une seule opération
- **Configuration** : toutes les options sont modifiables via le fichier `.env`

## Démarrage rapide

```bash
# 1. Copier la configuration (si besoin)
cp .env.example .env

# 2. Modifier .env selon vos besoins

# 3. Lancer l'application
docker compose up --build -d

# 4. Ouvrir dans le navigateur
# http://localhost:5000
```

## Variables d'environnement (.env)

| Variable | Description | Défaut |
|---|---|---|
| `APP_PORT` | Port d'écoute | `5000` |
| `APP_TITLE` | Titre affiché | `PDF Compressor & Splitter` |
| `MAX_UPLOAD_SIZE_MB` | Taille max d'upload | `100` |
| `DEFAULT_TARGET_SIZE_MB` | Taille cible par défaut | `5` |
| `MIN_TARGET_SIZE_MB` | Taille cible minimum | `0.1` |
| `MAX_TARGET_SIZE_MB` | Taille cible maximum | `50` |
| `DEFAULT_SPLIT_PAGES` | Pages par partie par défaut | `10` |
| `FILE_RETENTION_MINUTES` | Durée de conservation des fichiers | `30` |
| `GS_DPI_START` | DPI initial Ghostscript | `150` |
| `GS_DPI_MIN` | DPI minimum Ghostscript | `36` |

Voir `.env.example` pour la liste complète.

## Commandes utiles

```bash
# Arrêter
docker compose down

# Voir les logs
docker compose logs -f

# Reconstruire après modification
docker compose up --build -d
```

## Architecture

- **Backend** : Python / Flask
- **Compression** : Ghostscript (itération DPI/qualité)
- **Découpage** : pypdf
- **Conteneur** : Docker avec Python 3.12 + Ghostscript
