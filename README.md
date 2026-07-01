# Outil interne CACEM — PDF

Outil web dockerisé pour compresser et découper des PDF. Aucun fichier n'est conservé au-delà du traitement.

## Démarrage

```bash
docker compose up --build -d
```

Ouvrir : http://localhost:5000

## Configuration

Toute la configuration est dans `docker-compose.yml` (section `environment`). Aucun fichier `.env` n'est requis.

### Changer le port (si 5000 est déjà pris)

Modifier la ligne `ports` dans `docker-compose.yml`, ou lancer :

```bash
APP_PORT=5080 docker compose up --build -d
```

Puis accéder à http://localhost:5080

## Commandes utiles

```bash
docker compose down
docker compose logs -f
docker compose up --build -d
```

## Stack

- Python / Flask / Gunicorn
- PyMuPDF (compression)
- pypdf (découpage)
- Docker
