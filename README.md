# csv-analyst-agent

Analyste de données conversationnel pour fichiers CSV accessibles par URL.

Vous donnez le lien d'un fichier CSV (n'importe quel hébergeur, URL http(s)
directe), puis vous posez vos questions en langage naturel. L'agent répond avec
les chiffres réels de vos données, enchaîne les questions de suivi dans la même
conversation, et se souvient du fichier chargé et de tout ce qui a été discuté.

## Ce que fait l'agent

- **Charge un CSV depuis une URL** que vous donnez dans la conversation
  (téléchargement direct, maximum 50 Mo), avec `pandas` côté worker.
- **Outils fixes uniquement** — aucune exécution de code arbitraire sur les
  données :
  - `load-csv` : télécharge le CSV depuis l'URL, renvoie un `dataset_id` ;
  - `describe-columns` : types, valeurs manquantes, uniques, exemples,
    statistiques (min/max/moyenne/médiane/écart-type) ;
  - `filter-rows` : filtres cumulables (ET logique) — eq, ne, gt, gte, lt, lte,
    contains, startswith, endswith, in, not_in, between, isna, notna, regex ;
  - `reset-filters` : annule les filtres actifs ;
  - `group-aggregate` : agrégats par groupe — sum, mean, median, min, max,
    count, nunique, std, var — avec tri et limite de lignes.
- **Mémoire de conversation** : la boucle conversationnelle est un workflow
  durable (`InteractiveWorkflow`) qui garde une session d'agent distante
  (`RemoteSession`) vivante d'une question à l'autre ; l'état survit aux
  redémarrages du worker.

## Interagir avec l'agent

1. Le déploiement géré s'appelle `csv-analyst-agent-worker` (workflow
   `csv_analyst_agent`).
2. Dans Vibe (Mistral), attachez le workflow publié depuis le menu `+` d'une
   conversation, puis discutez : donnez le lien de votre CSV, posez vos
   questions, continuez tant que la session est ouverte (elle attend vos
   messages pendant 6 h).
3. Vous pouvez aussi démarrer une exécution depuis
   [Studio › Workflows](https://console.mistral.ai/build/workflows).

Aucun connecteur ni compte tiers : l'agent télécharge uniquement l'URL que
vous lui donnez, à chaque nouvelle conversation.

## Développement

```bash
bun install
bash tools/uv.sh sync --all-packages

# tests (helpers purs)
bash tools/uv.sh run --all-packages python -m pytest apps/worker/tests/test_csv_analyst.py -q

# règles du workflow
bunx nx run worker:semgrep

# worker local (nécessite MISTRAL_API_KEY dans .env)
mistral apps dev --filter worker --json
```

Le workflow vit dans
`apps/worker/src/worker/workflows/csv_analyst.py` ; le worker découvre
automatiquement les classes `@workflows.workflow.define` de ce paquet.
