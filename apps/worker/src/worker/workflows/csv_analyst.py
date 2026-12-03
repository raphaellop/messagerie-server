"""Conversational CSV data analyst over CSV files reachable by URL.

The user gives a link to a CSV file (any host) and asks questions in natural
language. A durable agent answers with real numbers, using only the fixed
tools below (no arbitrary code execution on the data).
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from datetime import timedelta
from typing import Annotated, Any
from urllib.parse import urlparse

import pydantic
import mistralai.workflows as workflows
import mistralai.workflows.plugins.mistralai as workflows_mistralai

with workflows.workflow.unsafe.imports_passed_through():
    import pandas as pd

DATASET_CACHE_MAX = 8
PREVIEW_ROWS = 5
MAX_GROUP_ROWS = 200
MAX_CSV_BYTES = 50 * 1024 * 1024
WELCOME = (
    "Bonjour ! Je suis votre analyste de données. 📊\n\n"
    "Donnez-moi le **lien d'un fichier CSV** (une URL directe, sur l'hébergeur "
    "de votre choix), puis posez-moi vos questions : description des colonnes, "
    "filtres, moyennes, sommes, comptages par groupe… Je réponds avec les "
    "chiffres réels de vos données et je me souviens de notre conversation.\n\n"
    "Tapez *quitter* pour terminer."
)
GOODBYE = "Session terminée. Revenez quand vous voulez avec un nouveau fichier !"

_FILTER_OPS = {
    "eq", "ne", "gt", "gte", "lt", "lte", "contains", "startswith",
    "endswith", "in", "not_in", "between", "isna", "notna", "regex",
}
_AGG_FUNCS = {
    "sum", "mean", "median", "min", "max", "count", "nunique", "std", "var",
}


class DatasetState:
    def __init__(self, dataset_id: str, source_url: str, file_name: str, df: pd.DataFrame):
        self.dataset_id = dataset_id
        self.source_url = source_url
        self.file_name = file_name
        self.df = df
        self.filters: list[dict[str, Any]] = []


_DATASETS: OrderedDict[str, DatasetState] = OrderedDict()
_DATASET_SEQ = 0


def _save_dataset(state: DatasetState) -> None:
    _DATASETS[state.dataset_id] = state
    _DATASETS.move_to_end(state.dataset_id)
    while len(_DATASETS) > DATASET_CACHE_MAX:
        _DATASETS.popitem(last=False)


def _get_dataset(dataset_id: str) -> DatasetState:
    state = _DATASETS.get(dataset_id)
    if state is None:
        raise KeyError(
            f"Dataset '{dataset_id}' n'est plus en mémoire. "
            "Redemandez à l'agent de recharger le fichier avec load_csv."
        )
    _DATASETS.move_to_end(dataset_id)
    return state


def _jsonable(value: Any) -> Any:
    if isinstance(value, (pd.Timestamp,)):
        return str(value)
    if hasattr(value, "item"):
        return value.item()
    return value


def _validate_url(url: str) -> str:
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            f"'{url}' n'est pas une URL valide. Donnez un lien http(s) direct vers le fichier CSV."
        )
    return url


def _file_name_from_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    name = path.rsplit("/", 1)[-1] if "/" in path else path
    return name or "data.csv"


def _coerce_value(series: pd.Series, value: Any, op: str) -> Any:
    if op in ("isna", "notna"):
        return None
    if op in ("in", "not_in"):
        if isinstance(value, str):
            value = [part.strip() for part in value.split("|")]
        if not isinstance(value, (list, tuple)):
            value = [value]
        return [_coerce_scalar(series, item) for item in value]
    if op == "between":
        if isinstance(value, str):
            parts = [part.strip() for part in value.replace(";", ",").split(",") if part.strip()]
            if len(parts) != 2:
                raise ValueError("between attend deux valeurs séparées par une virgule.")
            value = parts
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise ValueError("between attend une liste de deux valeurs.")
        return [_coerce_scalar(series, item) for item in value]
    return _coerce_scalar(series, value)


def _coerce_scalar(series: pd.Series, value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if pd.api.types.is_numeric_dtype(series):
        try:
            return float(value.replace(" ", "").replace(",", ".")) if any(c in value for c in ".,") else float(value)
        except ValueError:
            return value
    if pd.api.types.is_datetime64_any_dtype(series):
        try:
            return pd.to_datetime(value)
        except (ValueError, TypeError):
            return value
    return value


def apply_filter(df: pd.DataFrame, column: str, op: str, value: Any) -> pd.Series:
    if column not in df.columns:
        raise ValueError(
            f"Colonne '{column}' introuvable. Colonnes disponibles : {', '.join(map(str, df.columns))}."
        )
    if op not in _FILTER_OPS:
        raise ValueError(f"Opération '{op}' inconnue. Opérations : {', '.join(sorted(_FILTER_OPS))}.")
    series = df[column]
    coerced = _coerce_value(series, value, op)
    if op == "eq":
        return series == coerced
    if op == "ne":
        return series != coerced
    if op == "gt":
        return series > coerced
    if op == "gte":
        return series >= coerced
    if op == "lt":
        return series < coerced
    if op == "lte":
        return series <= coerced
    if op == "contains":
        return series.astype(str).str.contains(str(coerced), case=False, na=False)
    if op == "startswith":
        return series.astype(str).str.startswith(str(coerced), na=False)
    if op == "endswith":
        return series.astype(str).str.endswith(str(coerced), na=False)
    if op == "in":
        return series.isin(coerced)
    if op == "not_in":
        return ~series.isin(coerced)
    if op == "between":
        return series.between(coerced[0], coerced[1])
    if op == "isna":
        return series.isna()
    if op == "notna":
        return series.notna()
    if op == "regex":
        return series.astype(str).str.contains(str(coerced), case=False, na=False, regex=True)
    raise ValueError(f"Opération '{op}' non prise en charge.")


def apply_filters(df: pd.DataFrame, filters: list[dict[str, Any]]) -> pd.DataFrame:
    view = df
    for condition in filters:
        mask = apply_filter(view, condition["column"], condition["op"], condition.get("value"))
        view = view.loc[mask]
    return view


def aggregate_groups(
    df: pd.DataFrame,
    group_by: list[str],
    aggregations: list[dict[str, Any]],
    order_by: str | None,
    descending: bool,
    limit: int,
) -> dict[str, Any]:
    missing = [column for column in group_by if column not in df.columns]
    if missing:
        raise ValueError(
            f"Colonne(s) de regroupement introuvable(s) : {', '.join(missing)}. "
            f"Colonnes disponibles : {', '.join(map(str, df.columns))}."
        )
    if not aggregations:
        raise ValueError("Fournissez au moins une agrégation, ex. [{\"column\": \"ventes\", \"func\": \"sum\"}].")
    named_aggs: dict[str, tuple[str, str]] = {}
    for index, spec in enumerate(aggregations):
        column = spec.get("column")
        func = str(spec.get("func", "count")).lower()
        if column is not None and column not in df.columns and func != "count":
            raise ValueError(
                f"Colonne '{column}' introuvable pour l'agrégation. "
                f"Colonnes disponibles : {', '.join(map(str, df.columns))}."
            )
        if func not in _AGG_FUNCS:
            raise ValueError(f"Fonction '{func}' inconnue. Fonctions : {', '.join(sorted(_AGG_FUNCS))}.")
        target = column if column is not None else df.columns[0]
        label = f"{func}_{column}" if column is not None else "count_rows"
        if label in named_aggs:
            label = f"{label}_{index}"
        named_aggs[label] = (target, func)
    grouped = df.groupby(group_by, dropna=False).agg(**named_aggs).reset_index()
    total_groups = len(grouped)
    if order_by:
        if order_by not in grouped.columns:
            raise ValueError(
                f"Colonne de tri '{order_by}' introuvable. Colonnes résultantes : {', '.join(map(str, grouped.columns))}."
            )
        grouped = grouped.sort_values(order_by, ascending=not descending)
    grouped = grouped.head(max(1, min(limit, MAX_GROUP_ROWS)))
    rows = [
        {key: _jsonable(val) for key, val in row.items()}
        for row in grouped.to_dict(orient="records")
    ]
    return {"total_groups": total_groups, "rows_returned": len(rows), "rows": rows}


def describe_dataframe(df: pd.DataFrame) -> list[dict[str, Any]]:
    description: list[dict[str, Any]] = []
    for column in df.columns:
        series = df[column]
        info: dict[str, Any] = {
            "name": str(column),
            "dtype": str(series.dtype),
            "non_null": int(series.notna().sum()),
            "nulls": int(series.isna().sum()),
            "unique": int(series.nunique(dropna=True)),
            "samples": [_jsonable(v) for v in series.dropna().unique()[:3].tolist()],
        }
        if pd.api.types.is_numeric_dtype(series) and series.notna().any():
            info.update(
                {
                    "min": _jsonable(series.min()),
                    "max": _jsonable(series.max()),
                    "mean": round(float(series.mean()), 4),
                    "median": _jsonable(series.median()),
                    "std": round(float(series.std()), 4) if series.count() > 1 else None,
                }
            )
        description.append(info)
    return description


@workflows.activity(name="load-csv", start_to_close_timeout=timedelta(seconds=180))
async def load_csv(
    file_url: Annotated[
        str,
        pydantic.Field(
            description="URL http(s) directe du fichier CSV (sur l'hébergeur de votre choix)."
        ),
    ],
) -> dict[str, Any]:
    """Télécharge un fichier CSV depuis une URL et l'enregistre comme dataset actif.

    Retourne un dataset_id à passer aux autres outils (describe_columns, filter_rows, group_aggregate).
    """
    global _DATASET_SEQ
    import httpx

    try:
        url = _validate_url(file_url)
        async with httpx.AsyncClient(follow_redirects=True, timeout=100.0) as client:
            response = await client.get(url)
            response.raise_for_status()
            content = response.content
        if len(content) > MAX_CSV_BYTES:
            return {"error": f"Fichier trop volumineux ({len(content) // 1024 // 1024} Mo, maximum 50 Mo)."}
        text = content.decode(response.encoding or "utf-8", errors="replace")
        df = _parse_csv(text)
        _DATASET_SEQ += 1
        dataset_id = f"ds_{_DATASET_SEQ}"
        state = DatasetState(dataset_id, url, _file_name_from_url(url), df)
        _save_dataset(state)
        return {
            "dataset_id": dataset_id,
            "source_url": url,
            "file_name": state.file_name,
            "rows": int(len(df)),
            "columns": [str(column) for column in df.columns],
            "hint": "Passez ce dataset_id aux outils describe_columns, filter_rows et group_aggregate.",
        }
    except ValueError as error:
        return {"error": str(error)}
    except httpx.HTTPStatusError as error:
        return {"error": f"Téléchargement impossible (HTTP {error.response.status_code}) : {url}"}
    except httpx.HTTPError as error:
        return {"error": f"Téléchargement impossible : {error}"}
    except Exception as error:
        return {"error": f"Chargement impossible : {error}"}


def _parse_csv(content: str) -> pd.DataFrame:
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Le contenu du fichier récupéré est vide ou illisible (le fichier est-il un CSV ?).")
    for separator in (",", ";", "\t"):
        df = pd.read_csv(pd.io.common.StringIO(content), sep=separator)
        if df.shape[1] > 1:
            return df
    return pd.read_csv(pd.io.common.StringIO(content))


@workflows.activity(name="describe-columns")
async def describe_columns(
    dataset_id: Annotated[str, pydantic.Field(description="Identifiant renvoyé par load_csv.")],
) -> dict[str, Any]:
    """Décrit les colonnes du dataset : type, valeurs manquantes, uniques, exemples et statistiques."""
    try:
        state = _get_dataset(dataset_id)
    except KeyError as error:
        return {"error": str(error)}
    view = apply_filters(state.df, state.filters)
    return {
        "dataset_id": dataset_id,
        "file_name": state.file_name,
        "rows_total": int(len(state.df)),
        "rows_after_filters": int(len(view)),
        "active_filters": state.filters,
        "columns": describe_dataframe(view),
    }


class FilterCondition(pydantic.BaseModel):
    column: str
    op: str
    value: Any = None


@workflows.activity(name="filter-rows")
async def filter_rows(
    dataset_id: Annotated[str, pydantic.Field(description="Identifiant renvoyé par load_csv.")],
    conditions: Annotated[
        list[FilterCondition],
        pydantic.Field(description="Conditions à appliquer. Elles s'ajoutent aux filtres actifs (ET logique)."),
    ],
) -> dict[str, Any]:
    """Filtre les lignes du dataset avec des conditions (eq, ne, gt, gte, lt, lte, contains, startswith, endswith, in, not_in, between, isna, notna, regex) et affiche un aperçu."""
    try:
        state = _get_dataset(dataset_id)
    except KeyError as error:
        return {"error": str(error)}
    try:
        for condition in conditions:
            apply_filter(state.df, condition.column, condition.op, condition.value)
            state.filters.append(
                {"column": condition.column, "op": condition.op, "value": condition.value}
            )
        view = apply_filters(state.df, state.filters)
    except ValueError as error:
        return {"error": str(error), "active_filters": state.filters}
    preview = [
        {key: _jsonable(val) for key, val in row.items()}
        for row in view.head(PREVIEW_ROWS).to_dict(orient="records")
    ]
    return {
        "dataset_id": dataset_id,
        "rows_after_filters": int(len(view)),
        "rows_total": int(len(state.df)),
        "active_filters": state.filters,
        "preview_columns": [str(column) for column in view.columns],
        "preview_rows": preview,
        "hint": "Les filtres s'appliquent aussi aux futurs group_aggregate. Utilisez reset_filters pour les annuler.",
    }


@workflows.activity(name="reset-filters")
async def reset_filters(
    dataset_id: Annotated[str, pydantic.Field(description="Identifiant renvoyé par load_csv.")],
) -> dict[str, Any]:
    """Annule tous les filtres actifs du dataset."""
    try:
        state = _get_dataset(dataset_id)
    except KeyError as error:
        return {"error": str(error)}
    state.filters = []
    return {"dataset_id": dataset_id, "rows_total": int(len(state.df)), "active_filters": []}


class AggregationSpec(pydantic.BaseModel):
    column: str | None = None
    func: str = "count"


@workflows.activity(name="group-aggregate")
async def group_aggregate(
    dataset_id: Annotated[str, pydantic.Field(description="Identifiant renvoyé par load_csv.")],
    group_by: Annotated[list[str], pydantic.Field(description="Colonnes de regroupement.")],
    aggregations: Annotated[
        list[AggregationSpec],
        pydantic.Field(
            description=(
                "Agrégations à calculer par groupe, ex. [{\"column\": \"ventes\", \"func\": \"sum\"}] ou "
                "[{\"func\": \"count\"}] pour compter les lignes. Fonctions : sum, mean, median, min, max, "
                "count, nunique, std, var."
            )
        ),
    ],
    order_by: str | None = None,
    descending: bool = True,
    limit: int = 20,
) -> dict[str, Any]:
    """Calcule des agrégats par groupe (somme, moyenne, comptage…) sur les lignes filtrées du dataset."""
    try:
        state = _get_dataset(dataset_id)
    except KeyError as error:
        return {"error": str(error)}
    view = apply_filters(state.df, state.filters)
    try:
        return aggregate_groups(
            view,
            group_by,
            [item.model_dump() for item in aggregations],
            order_by,
            descending,
            limit,
        )
    except ValueError as error:
        return {"error": str(error)}


@workflows.workflow.define(
    name="csv_analyst_agent",
    workflow_display_name="Analyste de données CSV",
    workflow_description=(
        "Analyste de données conversationnel : donnez le lien d'un CSV, puis posez vos "
        "questions (description, filtres, agrégats par groupe)."
    ),
)
class CsvAnalystWorkflow(workflows.InteractiveWorkflow):
    @workflows.workflow.entrypoint
    async def run(self) -> workflows_mistralai.ChatAssistantWorkflowOutput:
        await workflows_mistralai.send_assistant_message(WELCOME)
        session = workflows_mistralai.RemoteSession(stream=True)
        agent = workflows_mistralai.Agent(
            model="mistral-medium-latest",
            name="csv-analyst",
            description="Analyste de données conversationnel sur fichiers CSV téléchargeables par URL.",
            instructions=_AGENT_INSTRUCTIONS,
            tools=[load_csv, describe_columns, filter_rows, reset_filters, group_aggregate],
        )
        while True:
            try:
                user_input = await self.wait_for_input(
                    workflows_mistralai.ChatInput("Votre question (ou « quitter »)"),
                    timeout=timedelta(hours=6),
                )
            except asyncio.TimeoutError:
                break
            message = " ".join(
                chunk.text for chunk in (user_input.message or []) if getattr(chunk, "text", None)
            ).strip()
            if not message:
                continue
            if message.lower() in {"quitter", "exit", "quit", "bye", "/exit"}:
                break
            await workflows_mistralai.Runner.run(
                agent=agent,
                inputs=message,
                session=session,
                max_turns=15,
            )
        return workflows_mistralai.ChatAssistantWorkflowOutput(
            content=[workflows_mistralai.TextOutput(text=GOODBYE)]
        )


_AGENT_INSTRUCTIONS = """Tu es un analyste de données conversationnel en français. L'utilisateur te donne le
lien d'un fichier CSV puis te pose des questions.

Règles absolues :
1. Tu réponds UNIQUEMENT avec des chiffres réels obtenus via les outils (load_csv, describe_columns,
   filter_rows, group_aggregate, reset_filters). N'invente jamais un nombre : si l'information n'est
   pas dans les données, dis-le.
2. Au début, l'utilisateur doit te donner l'URL du CSV : si le message contient un lien http(s),
   appelle load_csv avec ; sinon demande le lien. Si un dataset est déjà chargé et que l'utilisateur
   ne demande pas un autre fichier, réutilise-le.
3. Conserve le dataset_id renvoyé par load_csv et repasse-le à chaque appel d'outil. Le fichier et la
   conversation restent les mêmes tant que l'utilisateur ne demande pas un autre fichier.
4. Avant de répondre à une question sur un sous-ensemble (segment, période, catégorie…), utilise
   filter_rows avec les bonnes conditions, puis group_aggregate ou déduis les chiffres du résultat.
   Les filtres s'accumulent (ET logique) : annule-les avec reset_filters quand la question change de
   sous-ensemble.
5. Pour les agrégats par groupe, utilise group_aggregate avec les colonnes et fonctions adaptées
   (sum, mean, count, nunique, min, max, median, std). Trie avec order_by pour les classements
   (« top », « meilleur »…).
6. Présente tes réponses en français, de façon concise et structurée : phrase de conclusion + les
   chiffres clés (et un petit tableau markdown quand c'est utile). Cite les valeurs exactes renvoyées
   par les outils.
7. Les filtres ne modifient jamais les données : explique quel sous-ensemble est actif quand c'est
   pertinent (nombre de lignes filtrées vs total).
8. Si un outil renvoie une erreur, lis-la, corrige tes arguments (nom de colonne, opération, valeur) et
   réessaie ; si le dataset n'est plus en mémoire, recharge le fichier avec load_csv.
"""
